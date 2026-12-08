import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createApiSessionClient } from "./apiSession.mjs";

test("Tauri CSP allows credentialed local API and media requests", () => {
  const config = JSON.parse(
    readFileSync(new URL("../src-tauri/tauri.conf.json", import.meta.url), "utf8"),
  );
  const directives = Object.fromEntries(
    config.app.security.csp.split(";").map((directive) => {
      const [name, ...sources] = directive.trim().split(/\s+/);
      return [name, sources];
    }),
  );

  assert.ok(directives["connect-src"].includes("http://localhost:8765"));
  assert.ok(directives["media-src"].includes("http://localhost:8765"));
});

function response(status, body = {}) {
  return {
    status,
    ok: status >= 200 && status < 300,
    json: async () => body,
  };
}

function makeClient(overrides = {}) {
  const calls = [];
  let clock = 0;
  const client = createApiSessionClient({
    apiBase: "http://localhost:8765/api/v1",
    enabled: () => true,
    getBootstrapToken: async () => "a".repeat(64),
    now: () => clock,
    fetchImpl: async (input, init = {}) => {
      calls.push({ input: String(input), init });
      if (String(input).endsWith("/auth/session/renew")) return response(200, { expires_in: 300 });
      if (String(input).endsWith("/auth/session")) return response(201, { expires_in: 300 });
      return response(200, { projects: [] });
    },
    ...overrides,
  });
  return {
    client,
    calls,
    setTime(value) {
      clock = value;
    },
  };
}

test("bootstraps with a header and keeps credentials out of resource URLs", async () => {
  const { client, calls } = makeClient();
  const result = await client.fetch("http://localhost:8765/api/v1/projects");

  assert.equal(result.status, 200);
  assert.equal(calls[0].input, "http://localhost:8765/api/v1/auth/session");
  assert.equal(calls[0].init.headers.Authorization, `Bearer ${"a".repeat(64)}`);
  assert.equal(calls[0].init.credentials, "include");
  assert.equal(calls[1].init.credentials, "include");
  assert.equal(calls[1].init.headers, undefined);
  assert.equal(calls.some(({ input }) => input.includes("aaaa")), false);
});

test("renews before expiry and coalesces concurrent renewal requests", async () => {
  const { client, calls, setTime } = makeClient();
  await client.ensure();
  setTime(200_000);
  await Promise.all([client.ensure(), client.ensure()]);

  assert.equal(calls.filter(({ input }) => input.endsWith("/auth/session/renew")).length, 1);
});

test("rebootstraps and retries once after an expired session or sidecar restart", async () => {
  let projectRequests = 0;
  let bootstraps = 0;
  const { client, calls } = makeClient({
    fetchImpl: async (input, init = {}) => {
      calls.push({ input: String(input), init });
      if (String(input).endsWith("/auth/session")) {
        bootstraps += 1;
        return response(201, { expires_in: 300 });
      }
      if (String(input).endsWith("/api/v1/projects")) {
        projectRequests += 1;
        return response(projectRequests === 1 ? 401 : 200);
      }
      return response(500);
    },
  });

  const result = await client.fetch("http://localhost:8765/api/v1/projects");
  assert.equal(result.status, 200);
  assert.equal(bootstraps, 2);
  assert.equal(projectRequests, 2);
});

test("revokes a session and bootstraps a new one on the next request", async () => {
  const { client, calls } = makeClient();
  await client.ensure();
  await client.revoke();
  assert.equal(calls[1].input, "http://localhost:8765/api/v1/auth/session");
  assert.equal(calls[1].init.method, "DELETE");
  assert.equal(calls[1].init.credentials, "include");
  assert.equal(calls[1].init.keepalive, true);

  await client.ensure();
  assert.equal(
    calls.filter(({ input, init }) => input.endsWith("/auth/session") && init.method !== "DELETE").length,
    2,
  );
});

test("clears local session state when revocation fails", async () => {
  let shouldFailRevocation = false;
  let bootstraps = 0;
  const { client } = makeClient({
    fetchImpl: async (input, init = {}) => {
      if (init.method === "DELETE") {
        if (shouldFailRevocation) throw new Error("offline");
        return response(204);
      }
      if (String(input).endsWith("/auth/session")) {
        bootstraps += 1;
        return response(201, { expires_in: 300 });
      }
      if (String(input).endsWith("/auth/session/renew")) return response(200, { expires_in: 300 });
      return response(204);
    },
  });

  await client.ensure();
  shouldFailRevocation = true;
  await assert.rejects(client.revoke(), /offline/);
  shouldFailRevocation = false;
  await client.ensure();
  assert.equal(bootstraps, 2);
});

test("does not bootstrap in explicit local development mode", async () => {
  const { client, calls } = makeClient({
    enabled: () => false,
    getBootstrapToken: async () => {
      throw new Error("must not request a token");
    },
  });
  const result = await client.fetch("http://localhost:8765/api/v1/projects");

  assert.equal(result.status, 200);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.credentials, "include");
});

test("rejects malformed bootstrap tokens without sending them", async () => {
  const { client, calls } = makeClient({
    getBootstrapToken: async () => "not-a-token",
  });
  await assert.rejects(client.ensure(), /credential is invalid/);
  assert.equal(calls.length, 0);
});
