#![forbid(unsafe_code)]
mod doctor;
mod manifest_details;
#[cfg(test)]
mod plain_tests;
mod private_output_encoding;
mod private_output_file;
mod stats_details;

use serde::Serialize;
use std::env;
use std::io::{self, IsTerminal, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use toyboxes::{
    Error, Limits, Managed, Record, Report, Result, Stats, check_wasm_manifest, config,
};

const HELP: &str = "\
ToyBoxes - run a guest locally

  toyboxes run FILE [--memory 64MiB] [--storage 1MiB] [--cpu 0.25core] [--fuel N]
  toyboxes run FILE.toybox --input-file HOST_FILE  (Linux x86-64, macOS arm64, Windows x64 MSVC; no existing pool)
  toyboxes run FILE.toybox --input-file FIRST --aux-input-file SECOND  (two local files)
  toyboxes run FILE.toybox --input-stdin  (redirected finite input; Linux x86-64 and macOS arm64)
  toyboxes run FILE.toybox --output-stdout [--input-file HOST_FILE | --input-stdin]  (raw private output; redirect stdout)
  toyboxes run FILE.toybox --output-base64 --json  (encode private output in JSON)
  toyboxes run FILE.toybox --output-file ABSOLUTE_NEW_PATH  (GNU/Linux x86-64; do not overwrite)
  toyboxes init [--memory 128MiB] [--storage 8MiB] [--cpu 1core]
  toyboxes resize --memory SIZE --storage SIZE --cpu SHARE
  toyboxes check-config FILE.toybox [--details]  (settings and entry metadata only)
  toyboxes check-wasm FILE.toybox  (preparation checks, no instantiation or run)
  toyboxes doctor  (local configuration summary; no guest runs)
  toyboxes create FILE.toybox [FILE.toybox ...]
  toyboxes update NAME FILE.toybox
  toyboxes start NAME [NAME...]
  toyboxes stop NAME
  toyboxes restart NAME
  toyboxes list
  toyboxes stats [--details]
  toyboxes logs NAME
  toyboxes remove NAME

FILE: .wasm, .py (limited runtime), or .toybox. No native fallback.
start and restart stay in the foreground; use stop from a second terminal.
Managed commands use TOYBOXES_HOME or .toyboxes in this directory.
Add --json for one response on stdout. Other options: --help, --version.";

#[derive(Serialize)]
#[serde(untagged)]
enum Output {
    Text(String),
    Action {
        action: &'static str,
        name: String,
    },
    CreatedBatch {
        created: Vec<String>,
    },
    Pool(Limits),
    ResizedPool(Limits),
    List(Vec<Record>),
    Stats(Stats),
    StatsDetails(stats_details::StatsDetails),
    Reports(Vec<Report>),
    #[serde(skip_serializing)]
    Binary(Vec<u8>),
    Encoded(private_output_encoding::EncodedOutput),
    #[serde(skip_serializing)]
    FilePublished,
    Doctor(doctor::Diagnosis),
    ManifestDetails(manifest_details::ManifestDetails),
    WasmCheck {
        schema_version: u8,
        scope: &'static str,
        runtime: &'static str,
    },
}

#[derive(Serialize)]
struct Envelope<'a> {
    ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<&'a Error>,
    #[serde(skip_serializing_if = "Option::is_none")]
    data: Option<&'a Output>,
}

// Do not pass guest escape sequences or cursor movement commands to a terminal.
fn plain(out: &mut impl Write, text: &str) -> io::Result<()> {
    let bytes = text.as_bytes();
    let mut start = 0;
    for (index, c) in text.char_indices() {
        if c.is_control() && !matches!(c, '\n' | '\t') {
            if start < index {
                out.write_all(&bytes[start..index])?;
            }
            write!(out, "{}", c.escape_default())?;
            start = index + c.len_utf8();
        }
    }
    if start < bytes.len() {
        out.write_all(&bytes[start..])?;
    }
    if !text.is_empty() && !text.ends_with('\n') {
        writeln!(out)?;
    }
    Ok(())
}

impl Output {
    fn print(&self, out: &mut impl Write) -> io::Result<()> {
        match self {
            Self::Text(text) => plain(out, text)?,
            Self::Binary(_) => return Err(io::Error::other("binary output requires raw stdout")),
            Self::FilePublished => {}
            Self::Encoded(_) => return Err(io::Error::other("encoded output requires JSON")),
            Self::Doctor(diagnosis) => diagnosis.print(out)?,
            Self::ManifestDetails(details) => details.print(out)?,
            Self::WasmCheck { .. } => writeln!(
                out,
                "Wasm preparation checks passed; guest not instantiated or run"
            )?,
            Self::StatsDetails(details) => details.print(out)?,
            Self::Action { action, name } => writeln!(out, "{action}: {name}")?,
            Self::CreatedBatch { created } => {
                for name in created {
                    writeln!(out, "created: {name}")?;
                }
            }
            Self::Pool(limits) => writeln!(
                out,
                "Initialized: {} B memory, {} B storage, {} millicores",
                limits.memory, limits.storage, limits.cpu
            )?,
            Self::ResizedPool(limits) => writeln!(
                out,
                "Resized: {} B memory, {} B storage, {} millicores",
                limits.memory, limits.storage, limits.cpu
            )?,
            Self::List(records) => {
                writeln!(
                    out,
                    "NAME\tSTATE\tMEMORY (B)\tSTORAGE (B)\tMILLICORES\tFUEL USED"
                )?;
                for rec in records {
                    writeln!(
                        out,
                        "{}\t{}\t{}\t{}\t{}\t{}",
                        rec.name,
                        rec.state,
                        rec.limits.memory,
                        rec.limits.storage,
                        rec.limits.cpu,
                        rec.fuel_used
                    )?;
                }
            }
            Self::Stats(stats) => {
                let (used, cap) = (&stats.used, &stats.capacity);
                writeln!(
                    out,
                    "Running: {}\nMemory: {}/{} B\nStorage: {}/{} B\nCPU: {}/{} millicores",
                    stats.running,
                    used.memory,
                    cap.memory,
                    used.storage,
                    cap.storage,
                    used.cpu,
                    cap.cpu
                )?;
            }
            Self::Reports(reports) => {
                for report in reports {
                    if reports.len() > 1 || report.error.is_some() {
                        let status = report.error.as_ref().map_or("ok", |e| e.code.as_str());
                        writeln!(out, "[{}: {status}]", report.name)?;
                    }
                    plain(out, &report.logs)?;
                }
            }
        }
        Ok(())
    }
}

fn usage(message: &str) -> Error {
    Error::new("E_USAGE", message)
}

fn options<'a>(
    args: &'a [String],
    limits: &mut Limits,
    mut fuel: Option<&mut u64>,
    mut input: Option<&mut Option<&'a Path>>,
    mut aux: Option<&mut Option<&'a Path>>,
) -> Result<()> {
    let mut seen = Vec::new();
    for pair in args.chunks(2) {
        let [flag, value] = pair else {
            return Err(usage("each option needs one value"));
        };
        if seen.contains(&flag) {
            return Err(usage("duplicate option"));
        }
        seen.push(flag);
        match flag.as_str() {
            "--memory" => limits.memory = config::parse_bytes(value)?,
            "--storage" => limits.storage = config::parse_bytes(value)?,
            "--cpu" => limits.cpu = config::parse_cpu(value)?,
            "--fuel" => {
                let budget = fuel
                    .take()
                    .ok_or_else(|| usage("--fuel is only valid for run"))?;
                *budget = value
                    .parse::<u64>()
                    .ok()
                    .filter(|&n| n != 0 && value.bytes().all(|b| b.is_ascii_digit()))
                    .ok_or_else(|| usage("--fuel expects a positive integer"))?;
            }
            "--input-file" => {
                let slot = input
                    .take()
                    .ok_or_else(|| usage("--input-file requires run with a .toybox manifest"))?;
                if value.is_empty() || value.starts_with('-') {
                    return Err(usage("--input-file expects a local file path"));
                }
                *slot = Some(Path::new(value));
            }
            "--aux-input-file" => {
                let slot = aux.take().ok_or_else(|| {
                    usage("--aux-input-file requires run with a .toybox manifest")
                })?;
                if value.is_empty() || value.starts_with('-') {
                    return Err(usage("--aux-input-file expects a local file path"));
                }
                *slot = Some(Path::new(value));
            }
            _ => return Err(usage("unknown option; try toyboxes --help")),
        }
    }
    Ok(())
}

#[derive(Default)]
struct StreamMode {
    stdin: bool,
    stdout: bool,
    base64: bool,
    output_file: Option<PathBuf>,
}

fn take_stream_flags(args: &mut Vec<String>) -> Result<StreamMode> {
    let Some(first_flag) = args.iter().find(|arg| {
        matches!(
            arg.as_str(),
            "--input-stdin" | "--output-stdout" | "--output-base64" | "--output-file"
        )
    }) else {
        return Ok(StreamMode::default());
    };
    if args.iter().any(|arg| arg == "--output-file")
        && !matches!(args.as_slice(), [cmd, file, ..] if cmd == "run" && file.ends_with(".toybox") && !file.starts_with('-'))
    {
        return Err(usage("--output-file requires run with a .toybox manifest"));
    }
    if args.iter().any(|arg| arg == "--output-base64")
        && !matches!(args.as_slice(), [cmd, file, ..] if cmd == "run" && file.ends_with(".toybox") && !file.starts_with('-'))
    {
        return Err(usage(
            "--output-base64 requires run with a .toybox manifest",
        ));
    }
    if !matches!(args.as_slice(), [cmd, file, ..] if cmd == "run" && file.ends_with(".toybox")) {
        return Err(usage(if first_flag == "--input-stdin" {
            "--input-stdin requires run with a .toybox manifest"
        } else {
            "--output-stdout requires run with a .toybox manifest"
        }));
    }

    let mut mode = StreamMode::default();
    let mut file_input = false;
    let mut aux_input = false;
    let mut rest = args.split_off(2).into_iter();
    while let Some(flag) = rest.next() {
        match flag.as_str() {
            "--input-stdin" if mode.stdin => return Err(usage("duplicate --input-stdin")),
            "--output-stdout" if mode.stdout => return Err(usage("duplicate --output-stdout")),
            "--output-base64" if mode.base64 => return Err(usage("duplicate --output-base64")),
            "--output-file" => {
                if mode.output_file.is_some() {
                    return Err(usage("duplicate --output-file"));
                }
                let value = rest
                    .next()
                    .ok_or_else(|| usage("--output-file needs a path"))?;
                if value.is_empty() || value.starts_with('-') {
                    return Err(usage("--output-file needs a path"));
                }
                mode.output_file = Some(PathBuf::from(value));
            }
            "--output-base64" => mode.base64 = true,
            "--input-stdin" => mode.stdin = true,
            "--output-stdout" => mode.stdout = true,
            _ => {
                let value = rest
                    .next()
                    .ok_or_else(|| usage("each option needs one value"))?;
                if matches!(
                    value.as_str(),
                    "--input-stdin" | "--output-stdout" | "--output-base64" | "--output-file"
                ) {
                    return Err(usage("stream flags cannot be used as option values"));
                }
                file_input |= flag == "--input-file";
                aux_input |= flag == "--aux-input-file";
                args.extend([flag, value]);
            }
        }
    }
    if mode.stdin && aux_input {
        return Err(usage(
            "--input-stdin cannot be combined with --aux-input-file",
        ));
    }
    if mode.stdin && file_input {
        return Err(usage("--input-stdin cannot be combined with --input-file"));
    }
    if mode.output_file.is_some() && !private_output_file::SUPPORTED {
        return Err(private_output_file::unsupported());
    }
    if mode
        .output_file
        .as_ref()
        .is_some_and(|path| !path.to_str().is_some_and(private_output_file::valid_path))
    {
        return Err(usage(
            "--output-file requires an ordinary absolute new path",
        ));
    }
    // On Windows, reject a valid stdin mode before either stream is inspected.
    #[cfg(target_os = "windows")]
    if mode.stdin {
        return Err(Error::new(
            "E_CONFIG",
            "stdin input is supported only on Linux x86-64 and macOS arm64",
        ));
    }
    if mode.stdout && io::stdout().is_terminal() {
        return Err(usage("--output-stdout requires redirected stdout"));
    }
    Ok(mode)
}

fn captured_output(bytes: Vec<u8>, streams: &StreamMode) -> Result<Output> {
    if let Some(path) = &streams.output_file {
        private_output_file::publish(path, &bytes)?;
        Ok(Output::FilePublished)
    } else if streams.base64 {
        Ok(Output::Encoded(
            private_output_encoding::EncodedOutput::from_bytes(bytes)?,
        ))
    } else {
        Ok(Output::Binary(bytes))
    }
}

fn execute(args: &[String], streams: StreamMode) -> Result<Output> {
    let Some((command, rest)) = args.split_first() else {
        return Ok(Output::Text(HELP.into()));
    };
    // These diagnostics must not require or initialize a managed home.
    match (command.as_str(), rest) {
        ("help" | "-h" | "--help", []) => return Ok(Output::Text(HELP.into())),
        ("-V" | "--version", []) => return Ok(Output::Text(env!("CARGO_PKG_VERSION").into())),
        ("doctor", []) => return Ok(Output::Doctor(doctor::Diagnosis::collect())),
        ("doctor", _) => return Err(usage("doctor takes no arguments")),
        ("check-wasm", [file]) if !file.starts_with('-') => {
            check_wasm_manifest(Path::new(file))?;
            return Ok(Output::WasmCheck {
                schema_version: 1,
                scope: "wasm_preparation",
                runtime: "wasm",
            });
        }
        ("check-wasm", _) => return Err(usage("check-wasm needs one .toybox manifest")),
        ("check-config", [file, flag]) if flag == "--details" => {
            let spec = config::load(Path::new(file))?;
            return Ok(Output::ManifestDetails(
                manifest_details::ManifestDetails::from_spec(spec),
            ));
        }
        ("check-config", [file]) => {
            config::load(Path::new(file))?;
            return Ok(Output::Text("Configuration valid; guest not loaded".into()));
        }
        _ => {}
    }
    let home = match env::var_os("TOYBOXES_HOME") {
        Some(home) if home.is_empty() => return Err(usage("TOYBOXES_HOME must not be empty")),
        Some(home) => PathBuf::from(home),
        None => PathBuf::from(".toyboxes"),
    };
    if let Some(path) = &streams.output_file {
        private_output_file::precheck(path, &home)?;
    }
    let manager = Managed::new(home);
    Ok(match (command.as_str(), rest) {
        ("init", flags) => {
            let mut limits = Limits::pool_default();
            options(flags, &mut limits, None, None, None)?;
            manager.init(limits)?;
            Output::Pool(limits)
        }
        ("resize", flags) => {
            if flags.len() != 6
                || !["--memory", "--storage", "--cpu"].iter().all(|required| {
                    flags
                        .iter()
                        .step_by(2)
                        .any(|flag| flag.as_str() == *required)
                })
            {
                return Err(usage(
                    "resize requires --memory, --storage, and --cpu once each",
                ));
            }
            let mut capacity = Limits {
                memory: 0,
                storage: 0,
                cpu: 0,
            };
            options(flags, &mut capacity, None, None, None)?;
            manager.resize(capacity)?;
            Output::ResizedPool(capacity)
        }
        ("run", [file, flags @ ..]) => {
            let path = Path::new(file);
            let manifest = file.ends_with(".toybox");
            if flags
                .iter()
                .step_by(2)
                .any(|flag| flag == "--aux-input-file")
            {
                if !manifest || file.starts_with('-') {
                    return Err(usage(
                        "--aux-input-file requires run with a .toybox manifest",
                    ));
                }
                let mut pair = [false; 2];
                for option in flags.chunks(2) {
                    let [flag, value] = option else {
                        return Err(usage("each option needs one value"));
                    };
                    let index = match flag.as_str() {
                        "--input-file" => 0,
                        "--aux-input-file" => 1,
                        _ => continue,
                    };
                    if pair[index] {
                        return Err(usage("duplicate option"));
                    }
                    if value.is_empty() || value.starts_with('-') {
                        return Err(usage("file input expects a local file path"));
                    }
                    pair[index] = true;
                }
                if !pair[0] {
                    return Err(usage("--aux-input-file requires --input-file"));
                }
            }
            if !manifest && flags.iter().step_by(2).any(|flag| flag == "--input-file") {
                return Err(usage("--input-file requires run with a .toybox manifest"));
            }
            let mut spec = if manifest {
                config::load(path)?
            } else {
                config::direct(path)?
            };
            let mut input = None;
            let mut aux = None;
            options(
                flags,
                &mut spec.limits,
                Some(&mut spec.fuel),
                Some(&mut input),
                Some(&mut aux),
            )?;
            spec.validate()?;
            if let (Some(primary), Some(secondary)) = (input, aux) {
                if streams.stdout || streams.base64 || streams.output_file.is_some() {
                    return captured_output(
                        manager.run_with_input_pair_and_output(spec, primary, secondary)?,
                        &streams,
                    );
                }
                return Ok(Output::Reports(vec![
                    manager.run_with_input_pair(spec, primary, secondary)?,
                ]));
            }
            if streams.stdout || streams.base64 || streams.output_file.is_some() {
                let bytes = if streams.stdin {
                    manager.run_with_stdin_and_output(spec)?
                } else {
                    manager.run_with_output_file(spec, input)?
                };
                return captured_output(bytes, &streams);
            }
            let report = match (streams.stdin, input) {
                (true, _) => manager.run_with_stdin(spec)?,
                (false, Some(path)) => manager.run_with_input_file(spec, path)?,
                (false, None) => manager.run(spec)?,
            };
            Output::Reports(vec![report])
        }
        ("create", [file]) => {
            let spec = config::load(Path::new(file))?;
            let name = spec.name.clone();
            manager.create(spec)?;
            Output::Action {
                action: "created",
                name,
            }
        }
        ("create", files) if files.len() >= 2 => {
            if files.len() > Managed::MAX_REGISTRATIONS {
                return Err(Error::new("E_SIZE", "batch exceeds the registration limit"));
            }
            if files.iter().any(|file| file.starts_with('-')) {
                return Err(usage("create needs .toybox manifest paths"));
            }
            let mut specs = Vec::with_capacity(files.len());
            for (index, file) in files.iter().enumerate() {
                let spec = config::load(Path::new(file)).map_err(|error| {
                    Error::new(
                        error.code,
                        format!(
                            "could not load manifest {} of {}; check it with check-config",
                            index + 1,
                            files.len()
                        ),
                    )
                })?;
                specs.push(spec);
            }
            let created = specs.iter().map(|spec| spec.name.clone()).collect();
            manager.create_batch(specs)?;
            Output::CreatedBatch { created }
        }
        ("update", [name, file]) if !name.starts_with('-') && !file.starts_with('-') => {
            let spec = config::load(Path::new(file))?;
            manager.update(name, spec)?;
            Output::Action {
                action: "updated",
                name: name.clone(),
            }
        }
        ("update", _) => return Err(usage("update needs a name and one .toybox manifest")),
        ("list", []) => Output::List(manager.list()?),
        ("stats", []) => Output::Stats(manager.stats()?),
        ("stats", [flag]) if flag == "--details" => {
            Output::StatsDetails(stats_details::StatsDetails::from_stats(manager.stats()?)?)
        }
        ("logs", [name]) => Output::Text(manager.logs(name)?),
        ("start", names) if names.iter().any(|name| name == "--aux-input-file") => {
            return Err(usage(
                "--aux-input-file requires run with a .toybox manifest",
            ));
        }
        ("start", names) if names.iter().any(|name| name == "--input-file") => {
            return Err(usage("--input-file requires run with a .toybox manifest"));
        }
        ("start", names) if !names.is_empty() => Output::Reports(manager.start(names)?),
        ("restart", [name]) => Output::Reports(vec![manager.restart(name)?]),
        ("stop", [name]) => {
            manager.stop(name)?;
            Output::Action {
                action: "stop requested",
                name: name.clone(),
            }
        }
        ("remove", [name]) => {
            manager.remove(name)?;
            Output::Action {
                action: "removed",
                name: name.clone(),
            }
        }
        _ => {
            return Err(usage(
                "unknown command or wrong arguments; try toyboxes --help",
            ));
        }
    })
}

fn dispatch() -> io::Result<ExitCode> {
    let mut args = env::args_os().skip(1).collect::<Vec<_>>();
    let flags = args.iter().filter(|v| *v == "--json").count();
    let output_requested = args.iter().any(|v| v == "--output-stdout");
    let file_requested = args.iter().any(|v| v == "--output-file");
    let encoded_requested = args.iter().any(|v| v == "--output-base64");
    args.retain(|v| v != "--json");
    let result = if flags > 1 {
        Err(usage("duplicate --json"))
    } else if file_requested && (output_requested || encoded_requested || flags != 0) {
        Err(usage(
            "--output-file cannot be combined with --output-stdout, --output-base64, or --json",
        ))
    } else if encoded_requested && output_requested {
        Err(usage(
            "--output-base64 cannot be combined with --output-stdout",
        ))
    } else if encoded_requested && flags == 0 {
        Err(usage("--output-base64 requires --json"))
    } else if flags != 0 && output_requested {
        Err(usage("--output-stdout cannot be combined with --json"))
    } else {
        args.into_iter()
            .map(|v| {
                v.into_string()
                    .map_err(|_| usage("arguments must be UTF-8"))
            })
            .collect::<Result<Vec<_>>>()
            .and_then(|mut args| {
                let streams = take_stream_flags(&mut args)?;
                execute(&args, streams)
            })
    };
    if matches!(&result, Ok(Output::FilePublished)) {
        return Ok(ExitCode::SUCCESS);
    }
    if let Ok(Output::Binary(bytes)) = &result {
        let mut out = io::stdout().lock();
        if out.write_all(bytes).and_then(|()| out.flush()).is_err() {
            plain(
                &mut io::stderr().lock(),
                "E_IO: cannot write private output to stdout",
            )?;
            return Ok(ExitCode::FAILURE);
        }
        return Ok(ExitCode::SUCCESS);
    }
    let data = result.as_ref().ok();
    let error = match &result {
        Err(e) => Some(e),
        Ok(Output::Reports(reports)) => reports.iter().find_map(|r| r.error.as_ref()),
        _ => None,
    };
    let mut out = io::stdout().lock();
    if flags != 0 && !output_requested && !file_requested {
        let envelope = Envelope {
            ok: error.is_none(),
            error,
            data,
        };
        serde_json::to_writer(&mut out, &envelope)?;
        writeln!(out)?;
    } else {
        if let Some(data) = data {
            data.print(&mut out)?;
        }
        if let Some(error) = error {
            plain(
                &mut io::stderr().lock(),
                &format!("{}: {}", error.code, error.message),
            )?;
        }
    }
    if !file_requested {
        out.flush()?;
    }
    Ok(match error {
        None => ExitCode::SUCCESS,
        Some(e) if e.code == "E_USAGE" => ExitCode::from(2),
        Some(_) => ExitCode::FAILURE,
    })
}

fn main() -> ExitCode {
    dispatch().unwrap_or(ExitCode::FAILURE)
}
