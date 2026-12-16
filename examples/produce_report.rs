//! Publish a small offline report from an operator-supplied CSV.
//! Use only local paths in directories controlled by the operator. The
//! checkout, including the fixed Python script, is trusted.
#![forbid(unsafe_code)]

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{self, ExitCode};
use std::sync::atomic::{AtomicUsize, Ordering};
use toyboxes::{DEFAULT_FUEL, Limits, Report, Runtime, Session, Spec};

const JOB: &str = "offline-report";
const MAX_CSV_BYTES: usize = 4096;
const MAX_REPORT_BYTES: usize = 128;
const MAX_STAGE_ATTEMPTS: usize = 16;
type Result<T> = std::result::Result<T, &'static str>;

#[derive(Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Summary {
    count: u32,
    sum: i32,
    min: i32,
    max: i32,
}

fn read_csv(path: &Path) -> Result<String> {
    let ordinary_file = "input must be a readable regular file";
    let size_error = "input must contain 1 to 4096 bytes";
    // Reject links and special files before open. An operator-controlled
    // parent is necessary: this is not an anti-race API for shared paths.
    let info = fs::symlink_metadata(path).map_err(|_| ordinary_file)?;
    if !info.is_file() {
        return Err(ordinary_file);
    }
    if !(1..=MAX_CSV_BYTES as u64).contains(&info.len()) {
        return Err(size_error);
    }
    let file = File::open(path).map_err(|_| ordinary_file)?;
    let opened = file.metadata().map_err(|_| ordinary_file)?;
    if !opened.is_file() {
        return Err(ordinary_file);
    }
    if !(1..=MAX_CSV_BYTES as u64).contains(&opened.len()) {
        return Err(size_error);
    }
    let mut bytes = Vec::new();
    file.take(MAX_CSV_BYTES as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| ordinary_file)?;
    if !(1..=MAX_CSV_BYTES).contains(&bytes.len()) {
        return Err(size_error);
    }
    if opened.len() != info.len() || bytes.len() as u64 != opened.len() {
        return Err("input changed while reading");
    }
    let text_error = "input must be UTF-8 without NUL bytes";
    if bytes.contains(&0) {
        return Err(text_error);
    }
    String::from_utf8(bytes).map_err(|_| text_error)
}

fn verify_report(reports: &[Report], budget: u64) -> Result<Summary> {
    let [report] = reports else {
        return Err("unexpected report guest outcome");
    };
    if report.name != JOB || !(1..=budget).contains(&report.fuel_used) {
        return Err("unexpected report guest outcome");
    }
    if report.error.is_some() {
        return Err("report guest rejected the input or did not finish");
    }
    parse_summary(&report.logs)
}

fn parse_summary(logs: &str) -> Result<Summary> {
    let bad = "report guest returned an invalid summary";
    if logs.len() > MAX_REPORT_BYTES {
        return Err(bad);
    }
    let line = logs.strip_suffix('\n').ok_or(bad)?;
    // Serde's struct visitor can also accept a positional array.
    if !line.trim_start().starts_with('{') || line.contains(['\r', '\n']) {
        return Err(bad);
    }
    let summary: Summary = serde_json::from_str(line).map_err(|_| bad)?;
    if !(1..=32).contains(&summary.count)
        || !(-100..=100).contains(&summary.min)
        || !(-100..=100).contains(&summary.max)
        || summary.min > summary.max
    {
        return Err(bad);
    }
    let n = summary.count as i32;
    let (min, max) = (summary.min, summary.max);
    // If min and max are both attained, the remaining values must be
    // able to account for the sum. All values here are tightly bounded.
    if n == 1 {
        if min != max || summary.sum != min {
            return Err(bad);
        }
    } else if !((n - 1) * min + max..=min + (n - 1) * max).contains(&summary.sum) {
        return Err(bad);
    }
    Ok(summary)
}

struct StagedPath(PathBuf);

impl Drop for StagedPath {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn stage(parent: &Path, destination: &Path) -> Result<(StagedPath, File)> {
    static NEXT_STAGE: AtomicUsize = AtomicUsize::new(0);
    let name = destination.file_name().ok_or("output must name a file")?;
    let name = name.to_string_lossy();
    #[cfg(windows)]
    if name.contains(':') {
        return Err("output must name a regular destination, not a stream");
    }
    // Use a different extension even when the output itself ends in .tmp.
    // In particular, the generated sibling must not be the output name or
    // its case-insensitive/short-name alias on a supported local filesystem.
    let is_tmp = name
        .trim_end_matches([' ', '.'])
        .rsplit_once('.')
        .is_some_and(|(_, ext)| ext.eq_ignore_ascii_case("tmp"));
    let stage_ext = if is_tmp { "wip" } else { "tmp" };
    let mut opts = OpenOptions::new();
    opts.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    for _ in 0..MAX_STAGE_ATTEMPTS {
        let nonce = NEXT_STAGE.fetch_add(1, Ordering::Relaxed);
        let path = parent.join(format!(
            ".toyboxes-report-{}-{nonce}.{stage_ext}",
            process::id()
        ));
        match opts.open(&path) {
            Ok(file) => return Ok((StagedPath(path), file)),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(_) => return Err("could not stage output in its parent directory"),
        }
    }
    Err("could not reserve a temporary output name")
}

fn publish(output: &Path, bytes: &[u8]) -> Result<()> {
    let parent = output.parent().ok_or("output must name a file")?;
    let (staged, file) = stage(parent, output)?;
    {
        let mut file = file;
        file.write_all(bytes)
            .and_then(|()| file.sync_all())
            .map_err(|_| "could not write the staged output")?;
    }
    // Atomically create the destination without replacing any existing
    // file, directory, or link. No overwrite fallback on filesystems
    // without hard links. The file handle is closed before linking.
    match fs::hard_link(&staged.0, output) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => Err("output already exists"),
        Err(_) => Err("could not publish output without overwriting"),
    }
    // The RAII guard attempts to unlink only the staging name. The destination
    // stays published if cleanup fails. This does not sync the parent directory.
}

fn produce(input: &Path, output: &Path) -> Result<()> {
    if !cfg!(feature = "embedded-python") {
        return Err("this example requires bundled Python (embedded-python)");
    }
    if std::env::var_os("TOYBOXES_PYTHON").is_some() {
        return Err("this example requires bundled Python; unset TOYBOXES_PYTHON");
    }
    let csv = read_csv(input)?;
    let limits = Limits {
        memory: 9 << 20,
        storage: 0,
        cpu: 250,
    };
    let spec = Spec {
        name: JOB.to_owned(),
        entry: Path::new(env!("CARGO_MANIFEST_DIR")).join("examples/offline-report/guest.py"),
        runtime: Runtime::Python,
        limits,
        fuel: DEFAULT_FUEL,
        env: BTreeMap::from([("CSV_TEXT".to_owned(), csv)]),
        filesystem: false,
    };
    let budget = spec.fuel;
    let session = Session::new(limits).map_err(|_| "could not create the report guest session")?;
    let reports = session
        .run(&[spec], |_, _| false)
        .map_err(|_| "could not run the bundled report guest")?;
    let summary = verify_report(&reports, budget)?;
    // Only the typed, validated summary crosses from guest logs to the host
    // output. No guest-controlled path, formatting, program or flag is used.
    let mut bytes = serde_json::to_vec(&summary).map_err(|_| "could not encode the summary")?;
    bytes.push(b'\n');
    publish(output, &bytes)
}

fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let (Some(input), Some(output), None) = (args.next(), args.next(), args.next()) else {
        eprintln!("Usage: cargo run --locked --example produce_report -- INPUT.csv OUTPUT.json");
        return ExitCode::FAILURE;
    };
    match produce(Path::new(&input), Path::new(&output)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("produce_report: {error}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use toyboxes::Error;

    const GOOD: &str = "{\"count\":3,\"sum\":54,\"min\":-4,\"max\":31}\n";

    #[test]
    fn accepts_only_a_bounded_consistent_summary_in_one_line() {
        assert_eq!(
            serde_json::to_string(&parse_summary(GOOD).unwrap()).unwrap() + "\n",
            GOOD
        );
        let bad = [
            "",
            &GOOD[..GOOD.len() - 1],
            "{\"count\":3,\"sum\":54,\"min\":-4,\"max\":31}\r\n",
            "{\"count\":3,\n\"sum\":54,\"min\":-4,\"max\":31}\n",
            "{\"count\":3,\"count\":3,\"sum\":54,\"min\":-4,\"max\":31}\n",
            "{\"count\":3,\"sum\":54,\"min\":-4,\"max\":31,\"path\":\"out\"}\n",
            "{\"count\":3,\"sum\":54,\"min\":-4,\"max\":31} {}\n",
            "[3,54,-4,31]\n",
            "{\"count\":0,\"sum\":0,\"min\":0,\"max\":0}\n",
            "{\"count\":33,\"sum\":0,\"min\":0,\"max\":0}\n",
            "{\"count\":2,\"sum\":0,\"min\":1,\"max\":0}\n",
            "{\"count\":2,\"sum\":0,\"min\":-101,\"max\":1}\n",
            "{\"count\":1,\"sum\":2,\"min\":1,\"max\":2}\n",
            "{\"count\":2,\"sum\":8,\"min\":-5,\"max\":9}\n",
            "{\"count\":2,\"sum\":4.0,\"min\":-5,\"max\":9}\n",
        ];
        for logs in bad {
            assert!(parse_summary(logs).is_err());
        }
        assert!(parse_summary(&(GOOD.to_owned() + GOOD)).is_err());
        assert!(parse_summary(&(" ".repeat(MAX_REPORT_BYTES) + GOOD)).is_err());
        assert!(parse_summary("{\"count\":1,\"sum\":-100,\"min\":-100,\"max\":-100}\n").is_ok());
        assert!(parse_summary("{\"count\":32,\"sum\":3200,\"min\":100,\"max\":100}\n").is_ok());
    }

    #[test]
    fn report_must_be_the_expected_single_success_and_metered() {
        let mut report = Report {
            name: JOB.to_owned(),
            fuel_used: 1,
            logs: GOOD.to_owned(),
            error: None,
        };
        assert!(verify_report(std::slice::from_ref(&report), 1).is_ok());
        assert!(verify_report(&[], 1).is_err());
        assert!(verify_report(&[report.clone(), report.clone()], 1).is_err());
        report.name = "another".to_owned();
        assert!(verify_report(std::slice::from_ref(&report), 1).is_err());
        report.name = JOB.to_owned();
        report.fuel_used = 0;
        assert!(verify_report(std::slice::from_ref(&report), 1).is_err());
        report.fuel_used = 2;
        assert!(verify_report(std::slice::from_ref(&report), 1).is_err());
        report.error = Some(Error::new("E_TRAP", "private guest text"));
        assert!(verify_report(std::slice::from_ref(&report), 2).is_err());
    }

    struct Lab(PathBuf);

    impl Lab {
        fn new() -> Self {
            static NEXT_LAB: AtomicUsize = AtomicUsize::new(0);
            for _ in 0..16 {
                let seq = NEXT_LAB.fetch_add(1, Ordering::Relaxed);
                let path =
                    std::env::temp_dir().join(format!("toyboxes-report-{}-{seq}", process::id()));
                match fs::create_dir(&path) {
                    Ok(()) => return Self(path),
                    Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                    Err(error) => panic!("could not create test directory: {error}"),
                }
            }
            panic!("no test directory available")
        }
    }

    impl Drop for Lab {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn publish_refuses_replacement_and_cleans_its_staging_name() {
        let lab = Lab::new();
        let output = lab.0.join("report.json");
        publish(&output, GOOD.as_bytes()).unwrap();
        assert_eq!(fs::read(&output).unwrap(), GOOD.as_bytes());
        assert!(publish(&output, b"never replace").is_err());
        assert_eq!(fs::read(&output).unwrap(), GOOD.as_bytes());
        assert_eq!(fs::read_dir(&lab.0).unwrap().count(), 1);
        assert!(publish(&lab.0.join("missing/report.json"), b"no parent").is_err());
        assert_eq!(fs::read_dir(&lab.0).unwrap().count(), 1);
        #[cfg(unix)]
        {
            use std::os::unix::fs::{PermissionsExt, symlink};
            let mode = fs::metadata(&output).unwrap().permissions().mode();
            assert_eq!(mode & 0o077, 0);
            let link = lab.0.join("out-link.json");
            symlink(&output, &link).unwrap();
            assert!(publish(&link, b"never replace link").is_err());
            assert!(fs::symlink_metadata(&link).unwrap().is_symlink());
            assert_eq!(fs::read(&output).unwrap(), GOOD.as_bytes());
            assert_eq!(fs::read_dir(&lab.0).unwrap().count(), 2);
        }
    }

    #[test]
    fn read_rejects_nonfiles_and_bounds_bytes_and_encoding() {
        let lab = Lab::new();
        let input = lab.0.join("input.csv");
        assert!(read_csv(&lab.0).is_err());
        for bad in [
            &b""[..],
            &b"row\0"[..],
            &[0xff],
            &vec![b'x'; MAX_CSV_BYTES + 1],
        ] {
            fs::write(&input, bad).unwrap();
            assert!(read_csv(&input).is_err());
        }
        fs::write(&input, vec![b'x'; MAX_CSV_BYTES]).unwrap();
        assert_eq!(read_csv(&input).unwrap().len(), MAX_CSV_BYTES);
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            let link = lab.0.join("input-link.csv");
            symlink(&input, &link).unwrap();
            assert!(read_csv(&link).is_err());
        }
    }
}
