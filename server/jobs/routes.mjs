import { DatabaseSync } from "node:sqlite";
import { execFile, spawn } from "node:child_process";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const cli = fileURLToPath(new URL("../../bin/jobs-rec", import.meta.url));
const assets = new Map([
	["/jobs/workspace.js", ["workspace.mjs", "text/javascript"]],
	["/jobs/workspace.css", ["workspace.css", "text/css"]],
]);
const tabs = new Set([
	"/jobs",
	"/jobs/",
	"/jobs/opportunities",
	"/jobs/correspondence",
	"/jobs/runs",
]);
const baseHeaders = {
	"Cache-Control": "private, no-store, max-age=0",
	Pragma: "no-cache",
	"X-Robots-Tag": "noindex, nofollow",
	"X-Content-Type-Options": "nosniff",
	"Referrer-Policy": "no-referrer",
	Vary: "Cookie, Authorization",
	"Content-Security-Policy":
		"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'",
};
function reply(res, status, data = "", type = "text/plain") {
	res.writeHead(status, {
		...baseHeaders,
		"Content-Type": type + "; charset=utf-8",
	});
	res.end(data);
}
function run(args, env, input) {
	return new Promise((resolve, reject) => {
		const p = execFile(
			cli,
			args,
			{ env, timeout: 20000, maxBuffer: 64 * 1024 * 1024 },
			(err, stdout) => {
				if (err) reject(new Error("Private worker unavailable"));
				else {
					try {
						resolve(JSON.parse(stdout));
					} catch {
						reject(new Error("Invalid worker result"));
					}
				}
			},
		);
		p.stdin.on("error", () => {});
		p.stdin.end(input ? JSON.stringify(input) : undefined);
	});
}
async function jsonBody(req) {
	let size = 0;
	const chunks = [];
	for await (const chunk of req) {
		size += chunk.length;
		if (size > 4096) throw new Error("Body too large");
		chunks.push(chunk);
	}
	return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}
function startWorker(id, env) {
	const worker = spawn(
		cli,
		[
			"supervise",
			"--job",
			"jobs-reconcile",
			"--mode",
			"read-only",
			"--run",
			id,
		],
		{ env, stdio: "ignore" },
	);
	worker.on("error", () => {});
	worker.unref();
}
const filters = {
	state: [
		"needs-you",
		"waiting-on-them",
		"scheduled",
		"paused",
		"closed",
		"unknown",
	],
	owner: ["nick", "employer", "calendar", "none", "unknown"],
	reason: [
		"employer-rejected",
		"candidate-withdrew",
		"posting-closed-moved",
		"duplicate",
		"internally-not-selected",
		"reason-unknown",
	],
	source: [
		"personal-gmail",
		"withagents-gmail",
		"calendar",
		"linkedin",
		"desktop-jobs",
	],
	range: ["7", "30", "60"],
	sort: ["touch", "due"],
	match: ["matched", "review"],
};
function validFilters(params) {
	for (const [key, value] of params) {
		if (params.getAll(key).length !== 1) return false;
		if (key === "detail") {
			if (
				!/^[0-9a-f]{64}$/.test(value) &&
				![
					"audit",
					"coverage-all",
					"coverage-personal-gmail",
					"coverage-withagents-gmail",
					"coverage-linkedin",
					"coverage-calendar",
					"coverage-dashboard-publish",
					"coverage-desktop-jobs",
				].includes(value)
			)
				return false;
		} else if (key === "company" || key === "role") {
			if (!/^[0-9a-f]{16}$/.test(value)) return false;
		} else if (!Object.hasOwn(filters, key) || !filters[key].includes(value))
			return false;
	}
	return true;
}
export function jobsRoutes({ authenticate, ownerId, publicOrigin }) {
	return async (req, res, url) => {
		try {
			let principal;
			try {
				principal =
					authenticate &&
					(await authenticate(
						new Request(url, { headers: req.headers, method: req.method }),
					));
			} catch {
				return reply(res, 503);
			}
			if (!principal || !ownerId) return reply(res, 401);
			if (
				principal.id !== ownerId ||
				(process.env.JOBS_OWNER_ID && process.env.JOBS_OWNER_ID !== ownerId)
			)
				return reply(res, 403);
			if (!process.env.JOBS_DB) return reply(res, 503);
			let binding;
			try {
				const db = new DatabaseSync(process.env.JOBS_DB, { readOnly: true });
				try {
					binding = db
						.prepare("SELECT v FROM settings WHERE k='owner'")
						.get()?.v;
				} finally {
					db.close();
				}
			} catch {
				return reply(res, 503);
			}
			if (binding !== ownerId) return reply(res, 403);
			const page = tabs.has(url.pathname),
				asset = assets.get(url.pathname);
			const env = { ...process.env, JOBS_OWNER_ID: ownerId };
			if (page && !validFilters(url.searchParams)) return reply(res, 400);
			if (req.method === "GET" || req.method === "HEAD") {
				if (page || asset) {
					const [file, type] = asset || ["workspace.html", "text/html"];
					const bytes = await readFile(new URL(file, import.meta.url));
					return reply(res, 200, req.method === "HEAD" ? "" : bytes, type);
				}
				const receipt = /^\/api\/jobs\/evidence\/([0-9a-f]{64})$/.exec(
					url.pathname,
				);
				if (
					!receipt &&
					!["/api/jobs", "/api/jobs/audit"].includes(url.pathname)
				)
					return reply(res, 404);
				if (url.search) return reply(res, 400);
				if (!env.JOBS_DB) return reply(res, 503);
				const data = await run(
					receipt
						? ["evidence", "--id", receipt[1]]
						: [url.pathname.endsWith("/audit") ? "audit" : "view"],
					env,
				);
				if (receipt && data.image)
					return reply(
						res,
						200,
						req.method === "HEAD" ? "" : Buffer.from(data.image, "base64"),
						data.mime === "image/jpeg" ? "image/jpeg" : "image/png",
					);
				return reply(
					res,
					200,
					req.method === "HEAD" ? "" : JSON.stringify(data),
					"application/json",
				);
			}
			if (req.method !== "POST") return reply(res, 405);
			if (
				req.headers.origin !== publicOrigin ||
				req.headers["x-jobs-request"] !== "1" ||
				req.headers["content-type"]?.split(";")[0] !== "application/json"
			)
				return reply(res, 403);
			if (url.search || !env.JOBS_DB) return reply(res, 400);
			if (!["/api/jobs/control", "/api/jobs/review"].includes(url.pathname))
				return reply(res, 404);
			let body;
			try {
				body = await jsonBody(req);
			} catch {
				return reply(res, 400);
			}
			if (!body || typeof body !== "object" || Array.isArray(body))
				return reply(res, 400);
			if (url.pathname.endsWith("/review")) {
				const result = await run(["review"], env, body);
				return reply(res, 200, JSON.stringify(result), "application/json");
			}
			if (
				!/^[a-f0-9-]{32,36}$/.test(body.request) ||
				!["start", "pause", "resume", "cancel"].includes(body.action)
			)
				return reply(res, 400);
			if (body.action === "start") {
				if (!env.JOBS_SNAPSHOT) return reply(res, 503);
				const { run: runId } = await run(["admit"], env, {
					request: body.request,
				});
				startWorker(runId, env);
				return reply(
					res,
					202,
					JSON.stringify({ run: runId, request: body.request }),
					"application/json",
				);
			}
			if (!/^[a-f0-9]{32}$/.test(body.run)) return reply(res, 400);
			const receipt = await run(
				["control", body.action, "--run", body.run, "--request", body.request],
				env,
			);
			if (
				body.action === "resume" &&
				(await run(["control", "status", "--run", body.run], env)).state ===
					"Unknown"
			)
				startWorker(body.run, env);
			return reply(res, 202, JSON.stringify(receipt), "application/json");
		} catch {
			return reply(res, 409);
		}
	};
}
