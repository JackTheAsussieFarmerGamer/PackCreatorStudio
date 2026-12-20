//! All network access: allowed hosts only, checked downloads, and a cache.

use anyhow::{anyhow, bail, Context, Result};
use serde_json::Value;
use sha1::Digest;
use std::fs;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, SystemTime};
use ureq::http::Response;
use ureq::{Agent, Body};

pub struct Http {
    agent: Agent,
    hosts: Vec<String>,
    pub cache: PathBuf,
    /// Ignore saved copies of version lists and fetch them again.
    pub refresh: AtomicBool,
    allow_local: bool,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Hashes {
    pub sha1: String,
    pub sha512: String,
    pub sha256: String,
}

impl Hashes {
    /// The strongest hash available, with its name.
    fn best(&self) -> Option<(&'static str, &str)> {
        [("sha512", &self.sha512), ("sha256", &self.sha256), ("sha1", &self.sha1)]
            .into_iter()
            .find(|(_, v)| !v.is_empty())
            .map(|(k, v)| (k, v.as_str()))
    }

    pub fn matches(&self, path: &Path) -> bool {
        let Some((kind, expected)) = self.best() else {
            return path.metadata().is_ok_and(|m| m.len() > 0);
        };
        hash_file(path, kind).is_ok_and(|found| found.eq_ignore_ascii_case(expected))
    }
}

pub fn hash_file(path: &Path, kind: &str) -> Result<String> {
    fn run<D: Digest>(mut file: fs::File) -> Result<String> {
        let mut digest = D::new();
        let mut buffer = vec![0; 64 * 1024];
        loop {
            let n = file.read(&mut buffer)?;
            if n == 0 {
                return Ok(digest.finalize().iter().map(|b| format!("{b:02x}")).collect());
            }
            digest.update(&buffer[..n]);
        }
    }
    let file = fs::File::open(path)?;
    match kind {
        "sha512" => run::<sha2::Sha512>(file),
        "sha256" => run::<sha2::Sha256>(file),
        _ => run::<sha1::Sha1>(file),
    }
}

impl Http {
    pub fn new(hosts: Vec<String>, cache: PathBuf) -> Self {
        let agent = Agent::config_builder()
            .max_redirects(0) // followed by hand below, so each hop is checked
            .max_redirects_will_error(false)
            .http_status_as_error(false)
            .timeout_connect(Some(Duration::from_secs(15)))
            .timeout_recv_response(Some(Duration::from_secs(60)))
            .user_agent(format!("{}/{} (modpack to server pack converter)", crate::REPO, crate::APP_VERSION))
            .build()
            .into();
        Http { agent, hosts, cache, refresh: AtomicBool::new(false), allow_local: false }
    }

    pub fn allowed(&self, url: &str) -> bool {
        if self.allow_local && url.starts_with("http://127.0.0.1:") {
            return true;
        }
        let Some(rest) = url.strip_prefix("https://") else { return false };
        let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
        if authority.contains(['@', '\\']) {
            return false; // https://github.com@evil.example
        }
        let host = authority.split(':').next().unwrap_or("").to_lowercase();
        self.hosts.iter().any(|h| host == *h || host.strip_suffix(h.as_str()).is_some_and(|p| p.ends_with('.')))
    }

    fn send(&self, url: &str, headers: &[(&str, &str)], body: Option<&Value>) -> Result<Response<Body>> {
        let mut url = url.to_string();
        for hop in 0..6 {
            if !self.allowed(&url) {
                bail!("Downloading from this address is not allowed: {url}");
            }
            // Keys are only for the server they were meant for, never a redirect target.
            let headers = if hop == 0 { headers } else { &[] };
            let response = match body {
                Some(body) => {
                    let request = headers.iter().fold(self.agent.post(&url), |r, (k, v)| r.header(*k, *v));
                    request.send_json(body)
                }
                None => headers.iter().fold(self.agent.get(&url), |r, (k, v)| r.header(*k, *v)).call(),
            }
            .with_context(|| format!("Could not reach {}", host_of(&url)))?;

            let status = response.status().as_u16();
            if (300..400).contains(&status) {
                let next = response.headers().get("location").and_then(|v| v.to_str().ok());
                url = join(&url, next.ok_or_else(|| anyhow!("{} sent a broken redirect", host_of(&url)))?);
                continue;
            }
            if status >= 400 {
                bail!("{} answered with error {status} for {url}", host_of(&url));
            }
            return Ok(response);
        }
        bail!("Too many redirects from {}", host_of(&url))
    }

    fn retry<T>(&self, run: impl Fn() -> Result<T>) -> Result<T> {
        let mut wait = Duration::from_millis(600);
        for _ in 0..2 {
            match run() {
                Ok(value) => return Ok(value),
                // A refusal will not change; a dropped connection or a busy server might.
                Err(e) if ["error 40", "not allowed"].iter().any(|s| e.to_string().contains(s)) => return Err(e),
                Err(_) => std::thread::sleep(wait),
            }
            wait *= 3;
        }
        run()
    }

    pub fn json(&self, url: &str, headers: &[(&str, &str)], body: Option<&Value>) -> Result<Value> {
        self.retry(|| {
            let mut response = self.send(url, headers, body)?;
            let reader = response.body_mut().with_config().limit(200 << 20).reader();
            serde_json::from_reader(reader).with_context(|| format!("{} sent something unexpected", host_of(url)))
        })
    }

    pub fn text(&self, url: &str) -> Result<String> {
        self.retry(|| Ok(self.send(url, &[], None)?.body_mut().with_config().limit(50 << 20).read_to_string()?))
    }

    /// Fetch text that rarely changes. Falls back to the saved copy when offline.
    pub fn cached_text(&self, url: &str, max_age: Duration) -> Result<String> {
        let path = self.cache.join("lists").join(key(url));
        let age = path.metadata().and_then(|m| m.modified()).ok().and_then(|t| SystemTime::now().duration_since(t).ok());
        if !self.refresh.load(Ordering::Relaxed) && age.is_some_and(|age| age < max_age) {
            if let Ok(text) = fs::read_to_string(&path) {
                return Ok(text);
            }
        }
        match self.text(url) {
            Ok(text) => {
                let _ = self.save_list(url, &text);
                Ok(text)
            }
            Err(error) => fs::read_to_string(&path).map_err(|_| error),
        }
    }

    /// Keep a copy of a list for later. Tests use this to work without a network.
    pub fn save_list(&self, url: &str, text: &str) -> Result<()> {
        Ok(crate::paths::write_atomic(&self.cache.join("lists").join(key(url)), text.as_bytes())?)
    }

    pub fn cached_json(&self, url: &str, max_age: Duration) -> Result<Value> {
        serde_json::from_str(&self.cached_text(url, max_age)?)
            .with_context(|| format!("{} sent something unexpected", host_of(url)))
    }

    /// Where a file with these hashes is kept once downloaded.
    pub fn cached_file(&self, urls: &[String], hashes: &Hashes) -> PathBuf {
        let name = match hashes.best() {
            Some((_, hash)) => hash.chars().filter(char::is_ascii_alphanumeric).take(64).collect(),
            None => key(urls.first().map_or("", String::as_str)),
        };
        self.cache.join("files").join(name)
    }

    /// Download a file into the cache, trying each address, and check it.
    pub fn download(&self, urls: &[String], hashes: &Hashes, cancel: &AtomicBool) -> Result<PathBuf> {
        self.download_with(urls, hashes, cancel, &|_| {})
    }

    /// The same, calling `progress` with the number of bytes so far.
    pub fn download_with(&self, urls: &[String], hashes: &Hashes, cancel: &AtomicBool, progress: &dyn Fn(usize)) -> Result<PathBuf> {
        let path = self.cached_file(urls, hashes);
        if path.is_file() && hashes.matches(&path) {
            return Ok(path);
        }
        fs::create_dir_all(path.parent().unwrap())?;
        let mut problem = anyhow!("The pack gives no download address");
        for url in urls {
            let attempt = self.retry(|| {
                let mut response = self.send(url, &[], None)?;
                let mut reader = response.body_mut().with_config().limit(4 << 30).reader();
                let mut file = tempfile::NamedTempFile::new_in(path.parent().unwrap())?;
                let mut buffer = vec![0; 64 * 1024];
                let mut received = 0;
                loop {
                    if cancel.load(Ordering::Relaxed) {
                        bail!("Cancelled.");
                    }
                    let n = reader.read(&mut buffer).with_context(|| format!("{} stopped responding", host_of(url)))?;
                    if n == 0 {
                        break;
                    }
                    file.write_all(&buffer[..n])?;
                    received += n;
                    progress(received);
                }
                if !hashes.matches(file.path()) {
                    bail!("{} sent a file that does not match the pack's checksum", host_of(url));
                }
                file.persist(&path)?;
                Ok(())
            });
            match attempt {
                Ok(()) => return Ok(path),
                Err(error) => problem = error,
            }
            if cancel.load(Ordering::Relaxed) {
                break;
            }
        }
        Err(problem)
    }
}

fn key(url: &str) -> String {
    sha1::Sha1::digest(url.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
}

pub fn host_of(url: &str) -> &str {
    url.split("://").nth(1).unwrap_or(url).split(['/', '?']).next().unwrap_or(url)
}

fn join(base: &str, next: &str) -> String {
    if next.contains("://") {
        return next.to_string();
    }
    let scheme = base.split("://").next().unwrap_or("https");
    format!("{scheme}://{}/{}", host_of(base), next.trim_start_matches('/'))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    fn http(dir: &Path) -> Http {
        let mut http = Http::new(vec!["modrinth.com".into()], dir.into());
        http.allow_local = true;
        http
    }

    /// Answers each connection with the next canned response.
    fn serve(responses: Vec<String>) -> String {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = format!("http://{}", listener.local_addr().unwrap());
        std::thread::spawn(move || {
            for response in responses {
                let (mut stream, _) = listener.accept().unwrap();
                let _ = stream.read(&mut [0; 4096]);
                let _ = stream.write_all(response.as_bytes());
            }
        });
        address
    }

    fn ok(body: &str) -> String {
        format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len())
    }

    #[test]
    fn only_listed_hosts_are_allowed() {
        let http = Http::new(vec!["modrinth.com".into()], "x".into());
        assert!(http.allowed("https://cdn.modrinth.com/a.jar"));
        for bad in ["http://cdn.modrinth.com/a", "https://evilmodrinth.com/a", "https://modrinth.com.evil.io/a",
                    "https://modrinth.com@evil.io/a", "https://evil.io/?https://modrinth.com", "file:///etc/passwd"] {
            assert!(!http.allowed(bad), "{bad}");
        }
    }

    #[test]
    fn redirects_are_checked_too() {
        let dir = tempfile::tempdir().unwrap();
        let url = serve(vec!["HTTP/1.1 302 Found\r\nLocation: https://evil.io/x\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".into()]);
        let error = http(dir.path()).download(&[url], &Hashes::default(), &AtomicBool::new(false)).unwrap_err();
        assert!(error.to_string().contains("not allowed"), "{error}");
    }

    #[test]
    fn downloads_are_checked_and_cached() {
        let dir = tempfile::tempdir().unwrap();
        let good = Hashes { sha1: key("hello"), ..Default::default() };
        let urls = [serve(vec![ok("wrong"), ok("hello")])];
        let http = http(dir.path());
        let path = http.download(&urls, &good, &AtomicBool::new(false)).unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(), "hello");
        // The server has no answers left, so this has to come from the cache.
        assert_eq!(http.download(&urls, &good, &AtomicBool::new(false)).unwrap(), path);
    }

    #[test]
    fn lists_survive_being_offline() {
        let dir = tempfile::tempdir().unwrap();
        let url = serve(vec![ok("[1]")]);
        let http = http(dir.path());
        assert_eq!(http.cached_text(&url, Duration::ZERO).unwrap(), "[1]");
        assert_eq!(http.cached_text(&url, Duration::ZERO).unwrap(), "[1]");
    }
}
