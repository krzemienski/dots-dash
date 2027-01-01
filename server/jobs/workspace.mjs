const main = document.querySelector("main"),
	dialog = document.querySelector("dialog"),
	sheet = dialog.querySelector(".sheet");
const paths = [
	"/jobs",
	"/jobs/opportunities",
	"/jobs/correspondence",
	"/jobs/runs",
];
const names = ["Action desk", "Jobs", "Correspondence", "Runs"],
	small = ["Today", "Jobs", "Threads", "Runs"];
const states = [
	"Needs you",
	"Waiting on them",
	"Scheduled",
	"Paused",
	"Closed",
	"Unknown",
];
const reasons = [
	"employer rejected",
	"candidate withdrew",
	"posting closed/moved",
	"duplicate",
	"internally not selected",
	"reason unknown",
];
const accounts = [
	"Personal Gmail",
	"WithAgents Gmail",
	"LinkedIn",
	"Calendar",
	"Desktop Jobs",
];
let data = null,
	projection = null,
	openerKey = null,
	timer = null,
	pageLimit = 75,
	renderVersion = 0;
let previousScroll = 0,
	pending = null;
history.scrollRestoration = "manual";
const q = () => new URLSearchParams(location.search);
const tab = () =>
	Math.max(0, paths.indexOf(location.pathname.replace(/\/$/, "") || "/jobs"));
const slug = (s) =>
	s
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, "-")
		.replace(/-$/, "");
function el(tag, text, cls) {
	const n = document.createElement(tag);
	if (text !== null && text !== undefined) n.textContent = String(text);
	if (cls) n.className = cls;
	return n;
}
function box(cls, ...children) {
	const n = el("div", null, cls);
	n.append(...children.filter(Boolean));
	return n;
}
function btn(title, click, cls = "") {
	const n = el("button", title, cls);
	n.type = "button";
	n.onclick = click;
	return n;
}
function anchor(label, href) {
	const a = el("a", label);
	a.href = href;
	return a;
}
function evidence(label, href) {
	if (!href) return null;
	if (/^\/api\/jobs\/evidence\/[a-f0-9]{64}$/.test(href)) {
		const a = anchor(label, href);
		a.target = "_blank";
		a.rel = "noopener noreferrer";
		return a;
	}
	const u = new URL(href);
	const hosts = [
		"mail.google.com",
		"calendar.google.com",
		"www.linkedin.com",
		"boards.greenhouse.io",
		"job-boards.greenhouse.io",
		"job-boards.eu.greenhouse.io",
		"jobs.ashbyhq.com",
		"jobs.lever.co",
		"jobs.eu.lever.co",
		"jobs.smartrecruiters.com",
		"apply.workable.com",
		"ats.rippling.com",
		"jobs.gem.com",
	];
	if (
		u.protocol !== "https:" ||
		u.port ||
		u.username ||
		u.password ||
		!hosts.includes(u.hostname)
	)
		return null;
	const a = anchor(label, href);
	a.rel = "noopener noreferrer";
	a.target = "_blank";
	return a;
}
const stamp = (s) =>
	s
		? new Date(s).toLocaleString(undefined, {
				dateStyle: "medium",
				timeStyle: "short",
			})
		: "Unknown";
function fields(entries) {
	const dl = el("dl");
	for (const [k, v] of entries) {
		dl.append(el("dt", k), el("dd", v ?? "Unknown"));
	}
	return dl;
}
function note(t) {
	document.querySelector("#notice").textContent = t;
}
function go(i, params = {}) {
	const u = new URL(paths[i], location.origin);
	for (const [k, v] of Object.entries(params)) if (v) u.searchParams.set(k, v);
	history.pushState({ scroll: 0 }, "", u);
	pageLimit = 75;
	render();
	scrollTo(0, 0);
}
function setFilter(k, v) {
	const u = new URL(location.href);
	if (v) u.searchParams.set(k, v);
	else u.searchParams.delete(k);
	u.searchParams.delete("detail");
	history.pushState({ scroll: 0 }, "", u);
	pageLimit = 75;
	render();
	document.getElementById("filter-" + k)?.focus();
}
function filter(k, label, options) {
	const l = el("label", label),
		s = el("select");
	s.id = "filter-" + k;
	s.setAttribute("aria-label", label);
	for (const [v, t] of [["", "All"], ...options]) {
		const o = el("option", t);
		o.value = v;
		s.append(o);
	}
	s.value = q().get(k) || "";
	s.onchange = () => setFilter(k, s.value);
	l.append(s);
	return l;
}
const opts = (xs) => xs.map((x) => [slug(x), x]);
function navigation() {
	const n = document.querySelector("nav");
	n.replaceChildren();
	names.forEach((title, i) => {
		const a = anchor("", paths[i]);
		a.append(el("span", title, "desktop"), el("span", small[i], "mobile"));
		if (tab() === i) a.setAttribute("aria-current", "page");
		n.append(a);
	});
}
function openDetail(id, focusKey) {
	previousScroll = scrollY;
	openerKey = focusKey;
	history.replaceState({ scroll: previousScroll }, "");
	const u = new URL(location.href);
	u.searchParams.set("detail", id);
	history.pushState({ sheet: true, scroll: previousScroll }, "", u);
	showSheet(id);
}
function back() {
	if (history.state?.sheet) {
		history.back();
		return;
	}
	const u = new URL(location.href);
	u.searchParams.delete("detail");
	history.replaceState({}, "", u);
	render();
}
dialog.addEventListener("cancel", (e) => {
	e.preventDefault();
	back();
});
addEventListener("popstate", () => {
	const y = history.state?.scroll ?? previousScroll;
	render();
	requestAnimationFrame(() => {
		if (openerKey && !dialog.open) {
			main
				.querySelector('[data-record="' + CSS.escape(openerKey) + '"]')
				?.focus({ preventScroll: true });
		}
		scrollTo(0, y);
	});
});
function header(title) {
	main.append(el("h1", title));
}
function detailButton(id, label = "Details", cls = "", focusKey = id) {
	const b = btn(label, () => openDetail(id, focusKey), cls);
	b.dataset.record = focusKey;
	return b;
}
function row(title, description, meta, submeta, ...controls) {
	return box(
		"row",
		box("", el("h3", title), el("p", description)),
		box("", el("b", meta), el("small", submeta)),
		box("controls", ...controls),
	);
}
function healthClass(s) {
	return s === "Covered"
		? "ok"
		: s === "Offline"
			? "error"
			: s === "Partial" || s === "Stale"
				? "attention"
				: "muted";
}
function coverage() {
	const cov = projection?.coverage || [],
		group = box("group");
	for (const account of [...accounts, "Dashboard publish"]) {
		const all = cov.filter((c) => c.account === account);
		let s =
			["Partial", "Offline", "Unknown", "Stale", "Covered"].find((h) =>
				all.some((c) => c.status === h),
			) || "Unknown";
		if (account === "Dashboard publish") s = "staged";
		group.append(
			detailButton(
				"coverage-" + slug(account),
				account + " · " + s,
				"pill " + healthClass(s),
			),
		);
	}
	return group;
}
function completeness() {
	const c = projection?.coverage;
	return Boolean(c?.length && c.every((x) => x.status === "Covered"));
}
function zero() {
	return completeness()
		? "Empty · 0 in covered scope"
		: "No verified items in available evidence. Coverage is incomplete.";
}
function today() {
	return new Intl.DateTimeFormat("en-CA", {
		timeZone: "America/New_York",
		year: "numeric",
		month: "2-digit",
		day: "2-digit",
	}).format(new Date());
}
function desk() {
	header("Action desk");
	main.append(
		box(
			"meta",
			el("span", "Last reconciled " + stamp(data.last_reconciled), "muted"),
			detailButton(
				"coverage-all",
				completeness() ? "Coverage · Covered" : "Coverage · Gaps",
				"pill",
			),
		),
	);
	const roles = projection?.opportunities || [],
		totals = box("counters");
	for (const state of states.filter(
		(s) => !["Paused", "Unknown"].includes(s),
	)) {
		const n = roles.filter((o) => o.state === state).length,
			b = btn("", () => go(1, { state: slug(state) }), "counter");
		b.append(
			el(
				"strong",
				n || (completeness() ? "0" : "Unknown"),
				state === "Needs you" ? "attention" : "",
			),
			el("span", state),
		);
		totals.append(b);
	}
	main.append(totals);
	const gap =
		["Offline", "Partial", "Unknown", "Stale"]
			.map((status) => projection?.coverage.find((c) => c.status === status))
			.find(Boolean);
	if (gap)
		main.append(
			detailButton(
				"coverage-" + slug(gap.account),
				"Source gap · " + gap.account + " " + gap.status,
				"source-gap attention",
				"source-gap",
			),
		);
	main.append(el("h2", "Needs you"));
	const decisions = roles
		.filter((o) => o.state === "Needs you" && o.action)
		.sort(
			(a, b) =>
				Number(b.due === today()) - Number(a.due === today()) ||
				(a.due || "9999").localeCompare(b.due || "9999") ||
				a.id.localeCompare(b.id),
		);
	if (!decisions.length) main.append(el("p", zero()));
	for (const o of decisions)
		main.append(
			row(
				o.company,
				o.role,
				o.action,
				"Nick · " +
					(o.due ? "Due " + o.due : "No stated deadline") +
					" · " +
					o.latest.source,
				evidence("Open source", o.latest.link) ||
					detailButton(o.id, "Open source"),
			),
		);
	main.append(el("h2", "Waiting on them"));
	const waiting = roles
		.filter((o) => o.state === "Waiting on them")
		.sort((a, b) => b.last_touch.localeCompare(a.last_touch));
	if (!waiting.length) main.append(el("p", zero()));
	for (const o of waiting.slice(0, pageLimit))
		main.append(
			row(
				o.company,
				o.role,
				"Awaiting employer response",
				o.reason +
					" · Last evidence " +
					o.last_touch.slice(0, 10) +
					" · No stated next check",
				detailButton(o.id, "Thread"),
			),
		);
	more(waiting.length);
	main.append(el("h2", "Source coverage"), coverage());
}
function more(total) {
	if (total > pageLimit)
		main.append(
			btn("Show more", () => {
				pageLimit += 75;
				render();
			}),
		);
}
function inRange(s, range) {
	if (!range) return true;
	const days =
		(Date.parse(projection.until + "T23:59:59Z") - Date.parse(s)) / 86400000;
	return days >= 0 && days < Number(range);
}
function jobs() {
	header("Jobs");
	const p = q(),
		roles = projection?.opportunities || [];
	const values = (key) =>
		[...new Map(roles.map((o) => [o[key], o.id.slice(0, 16)])).entries()]
			.sort((a, b) => a[0].localeCompare(b[0]))
			.map(([text, id]) => [id, text]);
	const companies = values("company"),
		titles = values("role");
	if (projection) {
		const m = projection.metrics;
		main.append(
			el(
				"p",
				["submitted", "employer acknowledged", "interview booked", "advanced"]
					.map((k) => (m[k] || completeness() ? m[k] : "Unknown") + " " + k)
					.join(" · ") +
					(m.advanced_percent === null
						? " · Rate unavailable"
						: " · " + m.advanced_percent + "% advanced"),
			),
		);
	}
	main.append(
		box(
			"filters",
			filter("state", "State", opts(states)),
			filter(
				"owner",
				"Owner",
				opts(["Nick", "Employer", "Calendar", "None", "Unknown"]),
			),
			filter("company", "Company", companies),
			filter("role", "Role", titles),
			filter("source", "Source", opts(accounts)),
			filter("range", "Date range", [
				["7", "7 days"],
				["30", "30 days"],
				["60", "60 days"],
			]),
			filter("reason", "Closure reason", opts(reasons)),
			filter("sort", "Sort", [
				["due", "Due date"],
				["touch", "Last touch"],
			]),
		),
	);
	const selected = (k, v) => !p.has(k) || p.get(k) === slug(v);
	const rows = roles.filter(
		(o) =>
			selected("state", o.state) &&
			selected("owner", o.owner) &&
			selected("reason", o.reason) &&
			(!p.has("company") ||
				companies.find((x) => x[0] === p.get("company"))?.[1] === o.company) &&
			(!p.has("role") ||
				titles.find((x) => x[0] === p.get("role"))?.[1] === o.role) &&
			(!p.has("source") ||
				o.timeline.some((h) => slug(h.source) === p.get("source"))) &&
			inRange(o.last_touch, p.get("range")),
	);
	rows.sort((a, b) =>
		p.get("sort") === "due"
			? (a.due || "9999").localeCompare(b.due || "9999") ||
				a.id.localeCompare(b.id)
			: b.last_touch.localeCompare(a.last_touch) || a.id.localeCompare(b.id),
	);
	if (!rows.length) main.append(el("p", zero()));
	for (const o of rows.slice(0, pageLimit))
		main.append(
			row(
				o.company,
				o.role,
				o.stage,
				o.state + " · " + o.owner + " · " + o.reason,
				detailButton(o.id),
			),
		);
	more(rows.length);
}
function threads() {
	header("Correspondence");
	const p = q();
	main.append(
		box(
			"filters",
			filter(
				"source",
				"Account",
				opts(accounts.filter((s) => s !== "Desktop Jobs")),
			),
			filter("range", "Date range", [
				["7", "7 days"],
				["30", "30 days"],
				["60", "60 days"],
			]),
			filter("match", "Match", [
				["matched", "Matched"],
				["review", "Needs review"],
			]),
		),
		coverage(),
	);
	const items = (projection?.communications || [])
		.filter(
			(c) =>
				(!p.has("source") || slug(c.account) === p.get("source")) &&
				inRange(c.at, p.get("range")) &&
				(!p.has("match") ||
					(c.opportunity ? "matched" : "review") === p.get("match")),
		)
		.sort((a, b) => b.at.localeCompare(a.at));
	const seen = new Set();
	const rows = items.filter((c) => {
		const k = c.account + "|" + c.thread_id;
		if (seen.has(k)) return false;
		seen.add(k);
		return true;
	});
	if (!rows.length) main.append(el("p", zero()));
	for (const c of rows.slice(0, pageLimit)) {
		const role = projection.opportunities.find((o) => o.id === c.opportunity);
		main.append(
			row(
				role?.company || "Needs review",
				role?.role || c.account,
				c.classification === "notification_only"
					? "Notification only · Not direct"
					: c.direction,
				c.account + " · " + stamp(c.at),
				detailButton(c.id, "Thread"),
			),
		);
	}
	more(rows.length);
}
async function post(endpoint, payload) {
	const r = await fetch("/api/jobs/" + endpoint, {
		method: "POST",
		cache: "no-store",
		headers: { "content-type": "application/json", "x-jobs-request": "1" },
		body: JSON.stringify(payload),
	});
	if (!r.ok) {
		if ([401, 403].includes(r.status)) clearPrivate();
		throw Error("Request unconfirmed. Refresh the workspace before retrying.");
	}
	return r.json();
}
async function command(action, rid) {
	if (pending) return;
	const key = crypto.randomUUID();
	pending = { request: key, action };
	render();
	note("Pending · " + action);
	try {
		await post("control", { action, request: key, run: rid });
		await refresh();
	} catch (e) {
		pending = null;
		note(e.message);
		render();
	}
}
function runs() {
	header("Runs");
	const r = data.runs[0];
	const panel = box(
		"panel",
		el("h2", "Managed Codex"),
		fields([
			["Mode", "Read-only reconcile"],
			["State", r?.state || "Ready"],
			["Last checkpoint", r?.checkpoint ?? "None"],
			["Lease expiry", r?.expires ? stamp(r.expires * 1000) : "None"],
			["Heartbeat", r?.heartbeat ? stamp(r.heartbeat * 1000) : "None"],
			["Verified units", r?.checkpoint ?? 0],
			["Publish", "staged"],
			[
				"Proposed schedule",
				data.schedule === "off" ? "Off until enabled" : data.schedule,
			],
			["Last error", r?.errors?.at(-1)?.error || "None recorded"],
		]),
	);
	const controls = box("controls");
	for (const [a, title] of [
		["start", "Run now"],
		["pause", "Pause"],
		["resume", "Resume"],
		["cancel", "Cancel"],
	]) {
		const b = btn(
			title,
			() => command(a, r?.id),
			a === "start" ? "primary" : "",
		);
		b.disabled =
			!!pending ||
			Boolean(r?.pending.length) ||
			!(a === "start"
				? !r || ["Completed", "Failed", "Ended", "Unknown"].includes(r.state)
				: a === "resume"
					? ["Paused", "Unknown"].includes(r?.state)
					: ["Running", "Paused"].includes(r?.state));
		controls.append(b);
	}
	panel.append(controls);
	if (pending || r?.pending.length)
		panel.append(
			el(
				"p",
				"Pending · " + (pending?.action || r.pending[0].action),
				"attention",
			),
		);
	panel.append(detailButton("audit", "View audit"));
	main.append(
		box(
			"grid",
			panel,
			box(
				"panel",
				el("h2", "Existing Claude"),
				fields([
					["Observation", data.claude.state],
					["Last verified work", stamp(data.claude.last_verified_work)],
				]),
				el("p", "Controls not available here"),
			),
		),
		el("h2", "Source health"),
		coverage(),
		el("h2", "Writer health"),
		el("p", data.writer_health, "attention"),
	);
}
function render() {
	navigation();
	if (!data) return;
	main.replaceChildren();
	[desk, jobs, threads, runs][tab()]();
	if (q().has("detail")) showSheet(q().get("detail"));
	else if (dialog.open) {
		dialog.close();
		sheet.replaceChildren();
	}
}
async function showSheet(id) {
	sheet.replaceChildren(btn("Back", back));
	const h = el("h2", "Details");
	h.id = "detail-heading";
	sheet.append(h);
	if (!dialog.open) {
		dialog.showModal();
		sheet.querySelector("button").focus();
	}
	if (id.startsWith("coverage-")) {
		const source = id.slice(9);
		h.textContent = "Coverage";
		for (const c of projection?.coverage || []) {
			if (source !== "all" && slug(c.account) !== source) continue;
			sheet.append(
				el("h3", c.account + " / " + c.scope),
				fields([
					["Status", c.status],
					["Range", c.since + " through " + c.until],
					["Pages read", c.pages],
					["Next page", c.cursor ? "Available" : "None recorded"],
					["Last success", stamp(c.last_success)],
					["Remaining gap", c.failure || "None recorded"],
					[
						"Throttle history",
						c.throttle.map(stamp).join(", ") || "None recorded",
					],
				]),
			);
		}
		if (source === "all" || source === "dashboard-publish")
			sheet.append(
				el("h3", "Dashboard publish"),
				el("p", "Staged · " + data.writer_health),
			);
		return;
	}
	if (id === "audit") {
		h.textContent = "Run audit";
		const r = await fetch("/api/jobs/audit", { cache: "no-store" });
		if (!r.ok) {
			if ([401, 403].includes(r.status)) clearPrivate();
			else sheet.append(el("p", "Audit unavailable"));
			return;
		}
		const entries = await r.json();
		if (!dialog.open || q().get("detail") !== id) return;
		for (const e of entries)
			sheet.append(el("p", stamp(e.at) + " · " + e.action + " · " + e.detail));
		return;
	}
	const o = projection?.opportunities.find((x) => x.id === id),
		c = projection?.communications.find((x) => x.id === id);
	if (!o && !c) {
		sheet.append(el("p", "Record unavailable"));
		return;
	}
	if (o) {
		h.textContent = o.company + " / " + o.role;
		sheet.append(
			fields([
				["Stage", o.stage],
				["State", o.state],
				["Who", o.owner],
				["Reason", o.reason],
				["Verified", o.last_touch.slice(0, 10)],
				["Next step", o.action || o.reason],
				["Due", o.due || "No stated deadline"],
				["Source health", completeness() ? "Covered" : "Coverage gaps"],
			]),
		);
		const posting = evidence("Open posting", o.posting);
		if (posting) sheet.append(posting);
		sheet.append(el("h3", "Evidence timeline"));
		const ol = el("ol");
		for (const e of o.timeline) {
			const li = el(
				"li",
				(e.precision === "day" ? e.at.slice(0, 10) : stamp(e.at)) +
					" · " +
					e.source +
					" · " +
					(e.signal || "Correspondence") +
					(e.reason ? " · " + e.reason : ""),
			);
			const link = evidence("Open evidence", e.link);
			if (link) li.append(el("br"), link);
			ol.append(li);
		}
		sheet.append(
			ol,
			btn("Review correction", () => reviewForm(o, false)),
		);
	} else {
		h.textContent = c.account + " thread";
		const thread = projection.communications
			.filter((x) => x.thread_id === c.thread_id && x.account === c.account)
			.sort((a, b) => a.at.localeCompare(b.at));
		for (const item of thread) {
			sheet.append(
				el("h3", item.direction + " · " + stamp(item.at)),
				el(
					"p",
					item.classification === "notification_only"
						? "Notification only · Not direct"
						: item.classification.replaceAll("_", " "),
				),
			);
			for (const ev of item.history)
				if (ev.signal) sheet.append(el("p", stamp(ev.at) + " · " + ev.signal));
			const role = projection.opportunities.find(
				(o) => o.id === item.opportunity,
			);
			sheet.append(
				el(
					"p",
					role
						? "Latest verified status · " + role.state + " · " + role.reason
						: "Needs review",
				),
			);
			const advice = projection.reviews?.find(
				(x) => x.communication === item.id,
			);
			if (advice?.proposal)
				sheet.append(
					el(
						"p",
						"Codex suggestion · " +
							advice.proposal.classification +
							" · " +
							advice.proposal.confidence +
							" confidence",
					),
				);
			const link = evidence("Open original message", item.link);
			if (link) sheet.append(link);
			sheet.append(btn("Review match / split", () => reviewForm(item, true)));
		}
	}
}
function reviewForm(record, isComm) {
	sheet.querySelector(".review")?.remove();
	const form = box("review"),
		select = el("select"),
		label = el("label", isComm ? "Match or split" : "Correct status");
	const choices = isComm
		? [
				["split", "Remove match"],
				...projection.opportunities.map((o) => [
					o.id,
					o.company + " / " + o.role,
				]),
			]
		: ["paused", "waiting", ...reasons].map((s) => [s, s]);
	for (const [v, t] of choices) {
		const opt = el("option", t);
		opt.value = v;
		select.append(opt);
	}
	label.append(select);
	const why = el("label", "Reason"),
		text = el("textarea");
	text.maxLength = 240;
	why.append(text);
	const operation = crypto.randomUUID();
	const preview = btn("Preview correction", async () => {
		const kind = isComm
			? select.value === "split"
				? "split"
				: "match"
			: "state";
		const payload = {
			operation,
			target: record.id,
			kind,
			value: kind === "split" ? null : select.value,
			reason: text.value.trim(),
			batch: data.batch,
		};
		try {
			await post("review", { ...payload, preview: true });
			select.disabled = text.disabled = preview.disabled = true;
			form.append(
				el(
					"p",
					"Preview · " +
						select.selectedOptions[0].text +
						" · " +
						payload.reason,
				),
				btn(
					"Save correction",
					async () => {
						try {
							await post("review", { ...payload, preview: false });
							note("Correction saved");
							await refresh();
						} catch (e) {
							note(e.message);
						}
					},
					"primary",
				),
			);
		} catch (e) {
			note(e.message);
		}
	});
	form.append(label, why, preview);
	sheet.append(form);
	select.focus();
}
function clearPrivate() {
	data = projection = null;
	pending = null;
	clearTimeout(timer);
	dialog.close();
	sheet.replaceChildren();
	main.replaceChildren(el("h1", "Workspace unavailable"));
	note("");
}
async function refresh() {
	clearTimeout(timer);
	const epoch = ++renderVersion;
	try {
		const r = await fetch("/api/jobs", { cache: "no-store" });
		if (!r.ok) throw Error();
		const next = await r.json();
		if (epoch !== renderVersion) return;
		data = next;
		projection = next.view;
		if (
			pending &&
			next.runs.some((r) =>
				r.receipts.some((p) => p.request === pending.request && p.ack),
			)
		) {
			pending = null;
			note("Worker acknowledged the request");
		}
		render();
		if (
			tab() === 3 &&
			!dialog.open &&
			(pending ||
				next.runs.some((r) =>
					["Running", "Ready", "Paused", "Cancelling"].includes(r.state),
				))
		)
			timer = setTimeout(refresh, 1200);
	} catch {
		if (epoch === renderVersion) clearPrivate();
	}
}
addEventListener("pagehide", () => {
	++renderVersion;
	clearPrivate();
});
addEventListener("pageshow", (e) => {
	if (e.persisted) refresh();
});
refresh();
