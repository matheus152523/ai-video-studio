import { existsSync } from "node:fs";

const appBinaryPath = process.env.AI_VIDEO_STUDIO_E2E_APP;

if (!appBinaryPath || !existsSync(appBinaryPath)) {
  throw new Error("Set AI_VIDEO_STUDIO_E2E_APP to the installed Tauri executable.");
}

export const config = {
  runner: "local",
  specs: ["./e2e/**/*.e2e.mjs"],
  maxInstances: 1,
  logLevel: "warn",
  framework: "mocha",
  reporters: ["spec"],
  services: [
    [
      "@wdio/tauri-service",
      {
        appBinaryPath,
        driverProvider: "official",
        autoInstallTauriDriver: true,
        autoDownloadEdgeDriver: true,
        startTimeout: 90000,
      },
    ],
  ],
  capabilities: [{ browserName: "tauri" }],
  mochaOpts: {
    ui: "bdd",
    timeout: 15 * 60 * 1000,
    bail: true,
  },
};
