import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import net from "node:net";

const appBinaryPath = process.env.AI_VIDEO_STUDIO_E2E_APP;
const tauriDriverPath = process.env.AI_VIDEO_STUDIO_TAURI_DRIVER;
const edgeDriverPath = process.env.AI_VIDEO_STUDIO_EDGE_DRIVER;

for (const [name, filePath] of [
  ["AI_VIDEO_STUDIO_E2E_APP", appBinaryPath],
  ["AI_VIDEO_STUDIO_TAURI_DRIVER", tauriDriverPath],
  ["AI_VIDEO_STUDIO_EDGE_DRIVER", edgeDriverPath],
]) {
  if (!filePath || !existsSync(filePath)) {
    throw new Error(`Set ${name} to an existing file.`);
  }
}

let tauriDriverProcess;
let tauriDriverSpawnError;
let tauriDriverExit;

function stopTauriDriver() {
  if (tauriDriverProcess && tauriDriverProcess.exitCode === null) {
    tauriDriverProcess.kill();
  }
}

process.once("exit", stopTauriDriver);

async function waitForTauriDriver() {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    if (tauriDriverSpawnError) throw tauriDriverSpawnError;
    if (tauriDriverExit) {
      throw new Error(`tauri-driver exited before startup (${tauriDriverExit}).`);
    }

    const listening = await new Promise((resolve, reject) => {
      const socket = net.createConnection({ host: "127.0.0.1", port: 4444 });
      socket.once("connect", () => {
        socket.destroy();
        resolve(true);
      });
      socket.once("error", (error) => {
        if (error.code === "ECONNREFUSED") {
          resolve(false);
          return;
        }
        reject(error);
      });
    });

    if (listening) {
      const response = await fetch("http://127.0.0.1:4444/status");
      if (!response.ok) {
        throw new Error(`tauri-driver status returned HTTP ${response.status}.`);
      }
      const status = await response.json();
      if (status.value?.ready !== true) {
        throw new Error("tauri-driver did not report that it was ready.");
      }
      return;
    }

    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("tauri-driver did not listen on 127.0.0.1:4444 within 30 seconds.");
}

export const config = {
  runner: "local",
  specs: ["./creator-alpha.e2e.mjs"],
  maxInstances: 1,
  logLevel: "warn",
  host: "127.0.0.1",
  port: 4444,
  framework: "mocha",
  reporters: ["spec"],
  capabilities: [{ "tauri:options": { application: appBinaryPath } }],
  mochaOpts: {
    ui: "bdd",
    timeout: 15 * 60 * 1000,
    bail: true,
  },
  async beforeSession() {
    tauriDriverProcess = spawn(
      tauriDriverPath,
      ["--native-driver", edgeDriverPath],
      { stdio: "inherit", windowsHide: true },
    );
    tauriDriverProcess.once("error", (error) => {
      tauriDriverSpawnError = error;
    });
    tauriDriverProcess.once("exit", (code, signal) => {
      tauriDriverExit = `code ${code}, signal ${signal}`;
    });
    await waitForTauriDriver();
  },
  afterSession: stopTauriDriver,
};
