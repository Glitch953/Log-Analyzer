# Log Analyzer

A simple log file analyzer for the terminalby the  a open source project.

## Description

This tool is based on python . it read a log and file and show a summary activity by hour.
its print onlt the subject you care about, and the list's of the problem that will come.
you can use a filter by level (`DEBUG INFO WARNING ERROR CRITICAL`), by time, by text.
Stack traces stay attached to the entry they belong to, and there's a output with a colors if you'r  terminal supports it.
there's a small `sample.log` you use this file to test the tool.

## Screenshots

![Log Analyzer](screenshot.png)

## What You Need

- Python 3.9+ (Windows, Linux or macOS)
- No packages to install

### Downoad

- Clone the repository, or download it as a ZIP.

```
git clone https://github.com/Glitch953/Log-Analyzer.git
cd Log-Analyzer
```

- How To Run It On Kali:

```
tar -xzf log-analyzer-linux-kali.tar.gz
chmod +x log-analyzer
./log-analyzer stats sample.log
```

- Summary of a log file:

```
python main.py stats sample.log
```

- Show entries (only errors from 14:00 to 14:10, first 4):

```
python main.py show sample.log --level error,critical --since "2026-12-19 14:00" --until "2026-12-19 14:10" --head 4
```

```
python main.py top sample.log --min-level error -n 4
```

### Options

| Option | What it does |
| --- | --- |
| `-l`, `--level LEVELS` | only these levels, comma-separated (`error,warning`) |
| `--min-level LEVEL` | this level and anything more serious |
| `--since WHEN`, `--until WHEN` | time range (`YYYY-MM-DD`, `YYYY-MM-DD HH:MM` or `YYYY-MM-DD HH:MM:SS`) |
| `-g`, `--grep TEXT` | only messages containing `TEXT` |
| `-r`, `--regex PATTERN` | only messages matching a regular expression |
| `--case-sensitive` | make `--grep` and `--regex` case-sensitive |
| `--color auto\|always\|never` | colored output (default: `auto`) |
| `--head N`, `--tail N` | (`show`) first or last N entries |
| `--json` | (`stats`) print the summary as JSON |
| `--top N` | (`stats`) how many sources to list |
| `-n N` | (`top`) how many messages to list |

### Run the tests

```
python -m unittest discover -v
```

## Help

- missing color on windows use terminal he support it or use `--color never`.
- `No entries match these filters.`:check for the level name and the time range.`--since` and `--until` use the time written in the log.
- `no log entries found`: the file he didnt have a format (see **Log format**).

```
python main.py --help
```

## License

This project is licensed under the MIT License - see the LICENSE.md file for details

## Author

Ahmad Alhalawani
