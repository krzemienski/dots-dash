// Isolated browser suite verifies signed session cookies using a per-run random key.
import { createHmac, timingSafeEqual } from "node:crypto";
export async function authenticate(request) {
	const field = request.headers
		.get("cookie")
		?.split("; ")
		.find((s) => s.startsWith("jobs_session="));
	if (!field) return null;
	const [payload, mac] = field.slice("jobs_session=".length).split(".");
	if (!payload || !/^[a-f0-9]{64}$/.test(mac || "")) return null;
	const expected = createHmac("sha256", process.env.JOBS_TEST_KEY)
		.update(payload)
		.digest();
	if (!timingSafeEqual(expected, Buffer.from(mac, "hex"))) return null;
	const session = JSON.parse(Buffer.from(payload, "base64url").toString());
	return Date.now() < session.expires ? { id: session.id } : null;
}
