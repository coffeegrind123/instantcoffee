/**
 * Does a bash command bring text in from the web, and into which files?
 *
 * bash is general, so this can never be complete: `make docs` or `npm test` can
 * fetch anything. It reads the command the way a shell would split it, so a
 * tool counts only where a command starts, then unwraps what runs another
 * command (`sudo`, `timeout 20`, `xargs`, `bash -c '…'`) and opens a script
 * file that is about to run. When unsure whether a program given a URL fetches
 * it, the answer is yes: a needless fence costs a few lines, a missing one is
 * the failure.
 *
 * Imports nothing from pi, so the tests run it as it is.
 */

import { closeSync, openSync, readSync } from "node:fs";
import { basename, resolve } from "node:path";

/** Programs whose output is what a remote host sent. */
const FETCHERS = new Set([
	"curl", "wget", "wget2", "aria2c", "axel", "lynx", "w3m", "links", "elinks", "xh", "xhs", "http", "https",
	"httpie", "curlie", "nc", "ncat", "netcat", "socat", "telnet", "ftp", "lftp", "websocat", "yt-dlp",
]);

/** Programs that fetch only with some subcommands. */
const FETCHING_SUBCOMMANDS: Record<string, RegExp> = {
	gh: /^(?:(?:issue|pr|release|repo|run|gist|discussion|label|workflow) (?:view|list|diff|checks|status)|api|search)\b/,
	git: /^(?:ls-remote|archive .*--remote)\b/,
	npm: /^(?:view|info|show|search|v)\b/,
	pnpm: /^(?:view|info|show|search)\b/,
	yarn: /^(?:info|npm info)\b/,
	pip: /^(?:index|search)\b/,
	cargo: /^(?:search|info)\b/,
	openssl: /^s_client\b/,
};

/**
 * Programs that take a URL as plain text, or whose own output is not the page.
 * Any OTHER program given a URL counts as a fetch.
 */
const URL_IS_TEXT = new Set([
	"echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "sed", "awk", "gawk", "jq", "yq", "cat", "tee", "ls",
	"cd", "test", "[", "[[", "export", "local", "declare", "readonly", "set", "unset", "alias", "read", "true", "false",
	":", "return", "exit", "which", "type", "man", "find", "sort", "uniq", "head", "tail", "cut", "tr", "wc", "diff",
	"cp", "mv", "rm", "mkdir", "touch", "chmod", "ln", "basename", "dirname", "git", "gh", "npm", "pnpm", "yarn", "pip",
	"pip3", "cargo", "docker", "apt", "apt-get", "make", "sleep", "kill", "case", "for", "select", "function",
]);

/** Words before a command that are not the command. */
const KEYWORDS = new Set(["if", "then", "else", "elif", "while", "until", "do", "!", "{", "}"]);

/** Programs that run the command that follows; value: their options that take a separate argument. */
const WRAPPERS: Record<string, string> = {
	sudo: "ugpCDRTh", doas: "uC", time: "fo", command: "", builtin: "", exec: "a", nohup: "", setsid: "",
	nice: "n", ionice: "cnp", stdbuf: "ioe", timeout: "ks", env: "uCS", xargs: "aEeIiLlnPsd", parallel: "jIaNnLs", watch: "n",
	unbuffer: "",
	uv: "", uvx: "", busybox: "",
};
/** Options before the subcommand that take a separate argument: `gh -R o/r issue view`, `git -C dir ls-remote`. */
const GLOBAL_OPTIONS: Record<string, RegExp> = {
	gh: /^(?:-R|--repo|--hostname)$/,
	git: /^(?:-C|-c|--git-dir|--work-tree|--namespace)$/,
};
const CONTAINER_TOOLS = new Set(["docker", "podman", "nerdctl"]);
const FETCHER_IMAGE = /^[\w.-]+\/(?:curl|wget|lynx)(?::[\w.-]+)?$/;
const SHELLS = new Set(["bash", "sh", "zsh", "dash", "ksh"]);
const INTERPRETER = /^(?:python[\d.]*|node|nodejs|deno|bun|tsx|ts-node|perl|ruby|php|pwsh|powershell|lua|Rscript)$/;
const FETCH_API = new RegExp(
	[
		String.raw`\burllib(?:\d|\.request)\b`, String.raw`\burlopen\b`, String.raw`\brequests\.(?:get|post|put|request|Session)\b`,
		String.raw`\b(?:httpx|aiohttp|http\.client|websockets?|playwright|puppeteer|selenium|undici|axios|superagent)\b`,
		String.raw`\bsocket\.(?:socket|create_connection)\b`, String.raw`\bfetch\s*\(`, String.raw`\bgot\s*\(`,
		String.raw`['"](?:node:)?(?:https?|http2|net|tls)['"]`, String.raw`LWP::`, String.raw`\bHTTP::Tiny\b`,
		String.raw`\bNet::HTTP\b`, String.raw`\bopen-uri\b`, String.raw`\bURI\.open\b`, String.raw`\bcurl_(?:init|exec)\b`,
		String.raw`\bfile_get_contents\s*\(\s*['"]https?:`, String.raw`\b(?:Invoke-(?:WebRequest|RestMethod)|iwr|irm)\b`,
	].join("|"),
);

const URL_HOST = /\b(?:https?|ftp|wss?):\/\/(?:[^\s/@'"]*@)?(\[[^\]]*\]|[^\s/:'"`<>)]+)/g;
/** A name without a dot is a container or this machine; the ranges are the private ones. */
const LOCAL_HOST =
	/^(?:[^.[]+|\[::1\]|127\..*|0\.0\.0\.0|10\..*|192\.168\..*|172\.(?:1[6-9]|2\d|3[01])\..*|.*\.(?:local|localhost|internal))$/;

const MAX_SCRIPT_BYTES = 256 * 1024;
/** `bash -c "bash -c …"` and scripts that run scripts. */
const MAX_DEPTH = 4;

interface Segment {
	words: string[];
	/** Files this command's stdout goes to. */
	writes: string[];
	/** Files this command reads through `<`. */
	reads: string[];
	/** The command whose output is piped into this one. */
	piped?: Segment;
	stdin: string;
}

export interface WebFetch {
	fetches: boolean;
	/** Files the fetched text was saved to, as the command spells them. */
	files: string[];
}

function urls(text: string): { any: boolean; remote: boolean } {
	const hosts = [...text.matchAll(URL_HOST)].map((m) => m[1]);
	return { any: hosts.length > 0, remote: hosts.some((h) => !LOCAL_HOST.test(h)) };
}

/**
 * Split a command line into simple commands. Quotes, escapes, comments,
 * heredocs and redirections are honoured; expansions are left as written. The
 * bodies of `$(…)`, backticks and `<(…)` are returned separately, because they
 * run too, quoted or not.
 */
function split(source: string): { segments: Segment[]; nested: string[] } {
	const segments: Segment[] = [];
	const nested: string[] = [];
	const heredocs: { end: string; dash: boolean; segment: Segment }[] = [];
	let segment: Segment = { words: [], writes: [], reads: [], stdin: "" };
	let word: string | null = null;
	let redirect: "write" | "read" | "ignore" | "heredoc" | "heredoc-dash" | "herestring" | null = null;
	let i = 0;

	const endWord = () => {
		if (word === null) return;
		if (redirect === "write") segment.writes.push(word);
		else if (redirect === "read") segment.reads.push(word);
		else if (redirect === "herestring") segment.stdin += word;
		else if (redirect === "heredoc" || redirect === "heredoc-dash") {
			heredocs.push({ end: word, dash: redirect === "heredoc-dash", segment });
		} else if (redirect === null) segment.words.push(word);
		redirect = null;
		word = null;
	};
	const endSegment = (pipe = false) => {
		endWord();
		redirect = null;
		const done = segment;
		if (done.words.length || done.writes.length) segments.push(done);
		segment = { words: [], writes: [], reads: [], stdin: "" };
		if (pipe) segment.piped = done;
	};
	/** `i` is just past an opening bracket; returns the text up to its partner. */
	const bracketed = (): string => {
		const from = i;
		let depth = 1;
		let quote = "";
		for (; i < source.length; i++) {
			const c = source[i];
			if (c === "\\" && quote !== "'") i++;
			else if (quote) quote = c === quote ? "" : quote;
			else if (c === "'" || c === '"') quote = c;
			else if (c === "(") depth++;
			else if (c === ")" && --depth === 0) break;
		}
		return source.slice(from, i++);
	};
	/** At `$(` or a backtick: record the body, keep a placeholder in the word. */
	const substitution = (): boolean => {
		if (source.startsWith("$(", i)) {
			i += 2;
			nested.push(bracketed());
		} else if (source[i] === "`") {
			const close = source.indexOf("`", i + 1);
			const end = close < 0 ? source.length : close;
			nested.push(source.slice(i + 1, end));
			i = end + 1;
		} else return false;
		word = `${word ?? ""}$()`;
		return true;
	};

	while (i < source.length) {
		const c = source[i];
		if (c === "\\") {
			if (source[i + 1] !== "\n") word = (word ?? "") + (source[i + 1] ?? "");
			i += 2;
		} else if (c === "'") {
			const close = source.indexOf("'", i + 1);
			const end = close < 0 ? source.length : close;
			word = (word ?? "") + source.slice(i + 1, end);
			i = end + 1;
		} else if (c === '"') {
			word ??= "";
			i++;
			while (i < source.length && source[i] !== '"') {
				if (source[i] === "\\" && '"\\$`\n'.includes(source[i + 1] ?? "")) {
					word += source[i + 1];
					i += 2;
				} else if (!substitution()) word += source[i++];
			}
			i++;
		} else if (substitution()) {
			continue;
		} else if (c === "#" && word === null) {
			while (i < source.length && source[i] !== "\n") i++;
		} else if (c === "\n") {
			endSegment();
			i++;
			for (const h of heredocs.splice(0)) {
				while (i < source.length) {
					const nl = source.indexOf("\n", i);
					const line = source.slice(i, nl < 0 ? source.length : nl);
					i = nl < 0 ? source.length : nl + 1;
					if ((h.dash ? line.replace(/^\t+/, "") : line) === h.end) break;
					h.segment.stdin += `${line}\n`;
				}
			}
		} else if (c === "<" || c === ">") {
			// A digit or & glued to the front is a file descriptor, not a word.
			if (word !== null && /^(?:\d+|&)$/.test(word)) {
				const stderrOnly = word === "2";
				word = null;
				redirect = stderrOnly ? "ignore" : null;
			} else endWord();
			const discard: boolean = redirect === "ignore";
			if (source.startsWith("<(", i) || source.startsWith(">(", i)) {
				i += 2;
				nested.push(bracketed());
				word = "$()";
				endWord();
				continue;
			}
			const op = /^(?:<<<|<<-|<<|<>|<&|>>|>&|>\||[<>])/.exec(source.slice(i))![0];
			i += op.length;
			if (op === "<<<") redirect = "herestring";
			else if (op === "<<") redirect = "heredoc";
			else if (op === "<<-") redirect = "heredoc-dash";
			else if (op.startsWith("<")) redirect = op === "<&" ? "ignore" : "read";
			else redirect = op === ">&" || discard ? "ignore" : "write";
		} else if (c === "&" && source[i + 1] === ">") {
			endWord();
			word = "&";
			i++;
		} else if (";|&()".includes(c)) {
			// `||` is not a pipe; its second bar lands here too and resets the link.
			endSegment(c === "|" && source[i + 1] !== "|" && source[i - 1] !== "|");
			i++;
		} else if (/\s/.test(c)) {
			endWord();
			i++;
		} else {
			word = (word ?? "") + c;
			i++;
		}
	}
	endSegment();
	return { segments, nested };
}

/** The first script-sized part of a file, or null when it cannot be read. */
function readScript(path: string, cwd: string): string | null {
	let fd: number;
	try {
		fd = openSync(resolve(cwd, path), "r");
	} catch {
		return null;
	}
	try {
		const buffer = Buffer.alloc(MAX_SCRIPT_BYTES);
		const text = buffer.toString("utf8", 0, readSync(fd, buffer, 0, MAX_SCRIPT_BYTES, 0));
		return text.includes("\0") ? null : text;
	} catch {
		return null;
	} finally {
		closeSync(fd);
	}
}

/** Drop keywords, assignments and wrappers in front of the program. */
function unwrap(words: string[]): string[] {
	let w = words;
	for (;;) {
		const first = w[0];
		if (first === undefined) return w;
		if (KEYWORDS.has(first) || /^[A-Za-z_]\w*\+?=/.test(first)) {
			w = w.slice(1);
			continue;
		}
		const name = basename(first);
		if (!(name in WRAPPERS)) return w;
		const takesValue = WRAPPERS[name];
		let k = 1;
		while (k < w.length && (w[k].startsWith("-") || (name === "env" && /^\w+=/.test(w[k])))) {
			// `-n 4` takes the next word, `-n4` and `--opt=x` do not.
			k += /^-\w$/.test(w[k]) && takesValue.includes(w[k][1]) ? 2 : 1;
		}
		if (name === "timeout") k++; // the duration
		if (name === "uv") {
			if (w[k] !== "run") return w;
			k++;
			if (/\.py$/.test(w[k] ?? "")) return ["python3", ...w.slice(k)];
		}
		w = w.slice(k);
	}
}

/** The subcommand and what follows it, past the program's global options. */
function afterGlobalOptions(name: string, args: string[]): string[] {
	const takesValue = GLOBAL_OPTIONS[name];
	let k = 0;
	while (k < args.length && args[k].startsWith("-")) {
		k += takesValue?.test(args[k]) ? 2 : 1;
	}
	return args.slice(k);
}

/** What a shell reading its stdin would run: a heredoc of its own, or what is piped in. */
function shellInput(segment: Segment): string {
	if (segment.stdin) return segment.stdin;
	const from = segment.piped;
	if (!from) return "";
	const [program = "", ...text] = unwrap(from.words);
	return from.stdin || (/^(?:echo|printf)$/.test(basename(program)) ? text.join(" ") : "");
}

function codeFetches(code: string): boolean {
	const u = urls(code);
	// Code that names only local addresses talks to this machine's own servers.
	return FETCH_API.test(code) && (u.remote || !u.any);
}

/** Code an interpreter was handed: `-c`/`-e` text, a heredoc, or the script file. */
function interpreterFetches(words: string[], stdin: string, cwd: string): boolean {
	const args = words.slice(1);
	if (codeFetches([...args, stdin].join("\n"))) return true;
	const script = args.find((a) => !a.startsWith("-"));
	const code = script ? readScript(script, cwd) : null;
	return code !== null && codeFetches(code);
}

function segmentFetches(segment: Segment, cwd: string, remoteUrlInCommand: boolean, depth: number): boolean {
	const words = unwrap(segment.words);
	if (!words.length) return false;
	const name = basename(words[0]);
	const args = words.slice(1);
	if (FETCHERS.has(name)) return true;
	const subcommand = FETCHING_SUBCOMMANDS[name];
	if (subcommand?.test(afterGlobalOptions(name, args).join(" "))) return true;
	// The command inside a container prints here like any other.
	if (CONTAINER_TOOLS.has(name) && /^(?:exec|run|compose)$/.test(args[0] ?? "")) {
		return args.some((a) => FETCHERS.has(a) || FETCHER_IMAGE.test(a)) || args.some((a, k) => SHELLS.has(basename(a)) && inspect(args[k + 2] ?? "", cwd, depth + 1).fetches);
	}
	if (INTERPRETER.test(name)) return interpreterFetches(words, segment.stdin, cwd);
	if (SHELLS.has(name) || name === "eval" || name === "source" || name === ".") {
		if (name === "eval") return inspect(args.join(" "), cwd, depth + 1).fetches;
		const c = args.findIndex((a) => /^-\w*c$/.test(a));
		if (c >= 0) return inspect(args[c + 1] ?? "", cwd, depth + 1).fetches;
		const script = args.find((a) => !a.startsWith("-"));
		const input = script ? "" : shellInput(segment);
		if (input) return inspect(input, cwd, depth + 1).fetches;
		const code = script ? readScript(script, cwd) : null;
		return code !== null && inspect(code, cwd, depth + 1).fetches;
	}
	if (name === "find") {
		const x = args.findIndex((a) => /^-(?:exec|execdir|ok)$/.test(a));
		return x >= 0 && segmentFetches({ words: args.slice(x + 1), writes: [], reads: [], stdin: "" }, cwd, remoteUrlInCommand, depth);
	}
	if (words[0].includes("/")) {
		// A script run by its path: its first line says what reads it.
		const code = readScript(words[0], cwd);
		if (code?.startsWith("#!")) {
			const interpreter = code.slice(2, code.indexOf("\n")).trim().split(/[\s/]+/).pop() ?? "";
			return INTERPRETER.test(interpreter) ? codeFetches(code) : inspect(code, cwd, depth + 1).fetches;
		}
	}
	if (URL_IS_TEXT.has(name)) return false;
	// A program this file has never heard of, handed a web address directly or in a variable.
	const text = args.join(" ");
	return urls(text).remote || (remoteUrlInCommand && /\$/.test(text)) || (remoteUrlInCommand && name.startsWith("$"));
}

/** Files a command writes: redirections, `tee`, and the target of `cp` and `mv`. */
function outputs(segments: Segment[]): string[] {
	const files: string[] = [];
	for (const s of segments) {
		files.push(...s.writes);
		const w = unwrap(s.words);
		const names = w.slice(1).filter((a) => !a.startsWith("-"));
		const program = basename(w[0] ?? "");
		if (program === "tee") files.push(...names);
		if ((program === "cp" || program === "mv") && names.length > 1) files.push(names[names.length - 1]);
	}
	return files.filter((f) => !/^(?:-|&?\d|\/dev\/.*)$/.test(f));
}

/** Files a command leaves behind, whether or not it fetches. */
export function writtenFiles(command: string): string[] {
	return outputs(split(command).segments);
}

/** Where curl and wget put what they fetched, besides a redirection. */
function savedByFetcher(words: string[]): string[] {
	const w = unwrap(words);
	const name = basename(w[0] ?? "");
	if (!FETCHERS.has(name)) return [];
	const files: string[] = [];
	let byRemoteName = name.startsWith("wget") || name === "aria2c" || name === "axel";
	for (let k = 1; k < w.length; k++) {
		const a = w[k];
		const long = /^--(?:output|output-document|out)=(.+)$/.exec(a);
		const glued = name === "curl" ? /^-[A-Za-z]*?o(.+)$/.exec(a) : null;
		if (long) files.push(long[1]);
		else if (glued) files.push(glued[1]);
		else if (/^--(?:output|output-document|out)$/.test(a) || /^-[A-Za-z]*[oO]$/.test(a)) {
			// curl's -O takes no name; wget's -O does, and its -o is the log.
			if (name === "curl" && a.endsWith("O")) byRemoteName = true;
			else if (w[k + 1]) files.push(w[++k]);
		} else if (/^--remote-name(?:-all)?$/.test(a) || (name === "curl" && /^-[A-Za-z]*O[A-Za-z]*$/.test(a))) byRemoteName = true;
	}
	if (byRemoteName && !files.length) {
		for (const a of w.slice(1)) {
			const path = /^\w+:\/\/[^/]+\/([^?#]*)/.exec(a)?.[1];
			if (path !== undefined) files.push(path.split("/").pop() || "index.html");
		}
	}
	return files;
}

export function inspect(command: string, cwd: string, depth = 0): WebFetch {
	if (depth > MAX_DEPTH) return { fetches: false, files: [] };
	const { segments, nested } = split(command);
	const remote = urls(segments.map((s) => s.words.join(" ")).join("\n")).remote;
	let fetches = segments.some((s) => s.writes.concat(s.words).some((w) => /^\/dev\/(?:tcp|udp)\//.test(w)));
	fetches ||= /<>?\s*\/dev\/(?:tcp|udp)\//.test(command) && !URL_IS_TEXT.has(basename(unwrap(segments[0]?.words ?? [])[0] ?? ""));
	fetches ||= nested.some((n) => inspect(n, cwd, depth + 1).fetches);
	fetches ||= segments.some((s) => segmentFetches(s, cwd, remote, depth));
	if (!fetches) return { fetches, files: [] };

	const saved = segments.flatMap((s) => savedByFetcher(s.words)).filter((f) => f !== "-");
	return { fetches, files: [...outputs(segments), ...saved] };
}

/**
 * Files that hold web text. Matched by name, not full path: a command may `cd`
 * first, and a needless fence on a file with the same name costs little.
 */
export class WebFiles {
	private names = new Set<string>();

	add(files: string[]): void {
		for (const f of files) this.names.add(basename(f));
	}

	has(path: string): boolean {
		return this.names.has(basename(path));
	}

	/**
	 * Does a command name one of the files: as a word, inside one (`--file=p.html`,
	 * `open('p.html')`), through a glob, or as `< p.html`?
	 */
	usedBy(command: string): boolean {
		if (!this.names.size) return false;
		return split(command).segments.some((s) => s.words.concat(s.reads).some((w) => this.mentions(w)));
	}

	private mentions(word: string): boolean {
		if (this.has(word)) return true;
		const last = basename(word);
		const glob = /[*?]/.test(last)
			? new RegExp(`^${last.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".")}$`)
			: null;
		return [...this.names].some((name) => glob?.test(name) || namedInside(word, name));
	}
}

/** Is `name` a whole file name inside `text`, not the tail of a longer one? */
function namedInside(text: string, name: string): boolean {
	for (let at = text.indexOf(name); at >= 0; at = text.indexOf(name, at + 1)) {
		if (!/[\w.-]/.test(text[at - 1] ?? "") && !/[\w-]/.test(text[at + name.length] ?? "")) return true;
	}
	return false;
}
