// Only accept a local port, never a host supplied by a shell variable.
const port = Number(process.env.COACH_PORT ?? 8771);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error("Invalid browser test port");
}
export const testHome = `http://127.0.0.1:${port}/`;
