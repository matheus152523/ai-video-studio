import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const API = "http://localhost:8765/api/v1";
const E2E_DIR = path.dirname(fileURLToPath(import.meta.url));

let fixtureDirectory;
let fixturePath;
let fixtureName;
let fixtureDigest;
let exportedClipPath;
let projectName;
let projectId;
let mediaId;
let clipId;

function sha256File(filePath) {
  return createHash("sha256").update(readFileSync(filePath)).digest("hex");
}

async function pageRequest(route, init = {}) {
  return browser.execute(async (url, requestInit) => {
    const response = await fetch(url, { ...requestInit, credentials: "include" });
    const contentType = response.headers.get("content-type") ?? "";
    const body = contentType.includes("application/json")
      ? await response.json()
      : await response.text();
    return { status: response.status, contentType, body };
  }, `${API}${route}`, init);
}

async function waitForProjectCard() {
  let projectCard;
  await browser.waitUntil(async () => {
    const cards = await browser.$$(".project-card");
    for (const card of cards) {
      if (await card.$("h3").getText() === projectName) {
        projectCard = card;
        return true;
      }
    }
    return false;
  }, { timeout: 30000, interval: 250, timeoutMsg: "The E2E project did not appear in the library." });
  return projectCard;
}

async function openProject() {
  const projectCard = await waitForProjectCard();
  await projectCard.$("button=Abrir").click();
  await browser.$(".media-panel").waitForDisplayed({ timeout: 30000 });
}

async function setNumberField(labelPrefix, value) {
  const mediaCard = await browser.$(".media-card");
  const labels = await mediaCard.$$("label");
  for (const label of labels) {
    if (!(await label.getText()).trim().startsWith(labelPrefix)) continue;
    await label.$('input[type="number"]').setValue(value);
    return;
  }
  throw new Error(`Could not find the numeric field "${labelPrefix}".`);
}

async function installFetchRecorder() {
  await browser.execute(() => {
    window.__e2eFetchEvents = [];
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const url = typeof input === "string" ? input : input.url;
      const method = init?.method ?? "GET";
      const response = await originalFetch(input, init);
      if (url.includes("/auth/session") || url.endsWith("/hardware")) {
        window.__e2eFetchEvents.push({
          path: new URL(url).pathname,
          method,
          status: response.status,
        });
      }
      return response;
    };
  });
}

async function fetchEvents() {
  return browser.execute(() => window.__e2eFetchEvents ?? []);
}

async function setWebViewClockOffset(minutes) {
  await browser.execute((offsetMinutes) => {
    const originalNow = Date.now.bind(Date);
    window.__e2eOriginalNow = originalNow;
    Date.now = () => originalNow() + offsetMinutes * 60 * 1000;
  }, minutes);
}

async function restoreWebViewClock() {
  await browser.execute(() => {
    if (window.__e2eOriginalNow) {
      Date.now = window.__e2eOriginalNow;
      delete window.__e2eOriginalNow;
    }
  });
}

describe("Creator Alpha installed Tauri app", function () {
  this.timeout(15 * 60 * 1000);

  before(() => {
    const runnerTemp = process.env.RUNNER_TEMP || os.tmpdir();
    fixtureDirectory = mkdtempSync(path.join(runnerTemp, "ai-video-studio-e2e-"));
    fixtureName = "synthetic-black-video-with-audio.mp4";
    fixturePath = path.join(fixtureDirectory, fixtureName);
    exportedClipPath = path.join(fixtureDirectory, "authenticated-export.mp4");

    execFileSync("ffmpeg", [
      "-y",
      "-hide_banner",
      "-loglevel",
      "error",
      "-f",
      "lavfi",
      "-i",
      "testsrc2=size=640x360:rate=30:duration=8",
      "-f",
      "lavfi",
      "-i",
      "sine=frequency=440:sample_rate=48000:duration=8",
      "-vf",
      "drawbox=x=0:y=240:w=iw:h=120:color=black:t=fill",
      "-t",
      "8",
      "-c:v",
      "libx264",
      "-pix_fmt",
      "yuv420p",
      "-c:a",
      "aac",
      "-movflags",
      "+faststart",
      fixturePath,
    ], { windowsHide: true });

    const fixtureProbe = JSON.parse(execFileSync("ffprobe", [
      "-v",
      "error",
      "-show_entries",
      "stream=codec_type",
      "-of",
      "json",
      fixturePath,
    ], { encoding: "utf8", windowsHide: true }));
    const fixtureStreams = fixtureProbe.streams.map((stream) => stream.codec_type);
    assert.ok(fixtureStreams.includes("video"), "The generated fixture must contain video.");
    assert.ok(fixtureStreams.includes("audio"), "The generated fixture must contain audio.");
    fixtureDigest = sha256File(fixturePath);
  });

  after(() => {
    if (fixtureDirectory && existsSync(fixtureDirectory)) {
      rmSync(fixtureDirectory, { recursive: true, force: true });
    }
  });

  it("bootstraps, renews, and recovers an authenticated API session", async () => {
    await browser.$("h1").waitForDisplayed({ timeout: 90000 });
    assert.equal(await browser.$("h1").getText(), "Seus projetos");
    await browser.$(".connection.online").waitForDisplayed({ timeout: 90000 });
    await installFetchRecorder();

    const protectedRead = await pageRequest("/hardware");
    assert.equal(protectedRead.status, 200, "The installed app must bootstrap an authenticated API session.");

    await browser.execute(() => { window.__e2eFetchEvents = []; });
    const revoked = await pageRequest("/auth/session", { method: "DELETE" });
    assert.equal(revoked.status, 204, "The synthetic E2E session must be revocable.");
    const revokedRead = await pageRequest("/hardware");
    assert.equal(revokedRead.status, 401, "The API must reject the revoked session.");
    await browser.execute(() => { window.__e2eFetchEvents = []; });
    await browser.$("button=Consultar recursos").waitForEnabled({ timeout: 30000 });
    await browser.$("button=Consultar recursos").click();
    let recoveryEvents = [];
    try {
      await browser.waitUntil(async () => {
        recoveryEvents = await fetchEvents();
        return recoveryEvents.some((event) => event.path.endsWith("/hardware") && event.status === 401)
          && recoveryEvents.some((event) => event.path.endsWith("/auth/session") && event.method === "POST" && event.status === 201)
          && recoveryEvents.some((event) => event.path.endsWith("/hardware") && event.status === 200);
      }, { timeout: 30000, interval: 250, timeoutMsg: "The app did not recover from the revoked session." });
    } catch (error) {
      throw new Error(
        `The app did not recover from the revoked session. Captured requests: ${JSON.stringify(recoveryEvents)}`,
        { cause: error },
      );
    }
    assert.ok(
      recoveryEvents.some((event) => event.path.endsWith("/hardware") && event.status === 401),
      "A protected request must observe the revoked session before recovery.",
    );
    await browser.$("button=Atualizar diagnóstico").waitForEnabled({ timeout: 30000 });

    await browser.execute(() => { window.__e2eFetchEvents = []; });
    await setWebViewClockOffset(29);
    try {
      await browser.$("button=Atualizar diagnóstico").click();
      await browser.waitUntil(async () => {
        const events = await fetchEvents();
        return events.some((event) => event.path.endsWith("/auth/session/renew") && event.status === 200)
          && events.some((event) => event.path.endsWith("/hardware") && event.status === 200);
      }, { timeout: 30000, interval: 250, timeoutMsg: "The app did not renew its near-expiry session." });
      const renewals = await fetchEvents();
      assert.ok(
        renewals.some((event) => event.path.endsWith("/auth/session/renew") && event.status === 200),
        "A protected request near expiry must renew the session in the WebView.",
      );
      await browser.$("button=Atualizar diagnóstico").waitForEnabled({ timeout: 30000 });
    } finally {
      await restoreWebViewClock();
    }

    await browser.execute(() => { window.__e2eFetchEvents = []; });
    await setWebViewClockOffset(60);
    try {
      await browser.$("button=Atualizar diagnóstico").click();
      await browser.waitUntil(async () => {
        const events = await fetchEvents();
        return events.some((event) => event.path.endsWith("/auth/session") && event.method === "POST" && event.status === 201)
          && events.some((event) => event.path.endsWith("/hardware") && event.status === 200);
      }, { timeout: 30000, interval: 250, timeoutMsg: "The app did not bootstrap and complete a protected request after its client-side expiry." });
      const expiryEvents = await fetchEvents();
      assert.ok(
        !expiryEvents.some((event) => event.path.endsWith("/auth/session/renew")),
        "An expired client session must bootstrap a new session instead of attempting renewal.",
      );
      await browser.$("button=Atualizar diagnóstico").waitForEnabled({ timeout: 30000 });
    } finally {
      await restoreWebViewClock();
    }
  });

  it("imports and plays synthetic audio/video and navigates the timeline", async () => {
    projectName = `Synthetic WebView E2E ${Date.now()}`;
    await browser.$("#project-name").setValue(projectName);
    await browser.$("button=Novo projeto").click();
    await waitForProjectCard();

    const projectsResponse = await pageRequest("/projects");
    assert.equal(projectsResponse.status, 200);
    const project = projectsResponse.body.find((item) => item.name === projectName);
    assert.ok(project, "The project must be persisted by the local API.");
    projectId = project.id;
    await openProject();

    await browser.$("#video-file").setValue(fixturePath);
    await browser.$("button=Importar vídeo").click();
    await browser.waitUntil(async () => {
      const response = await pageRequest(`/projects/${projectId}/media`);
      return response.status === 200 && response.body.length === 1;
    }, { timeout: 120000, interval: 1000, timeoutMsg: "The synthetic audiovisual fixture was not imported." });

    const mediaResponse = await pageRequest(`/projects/${projectId}/media`);
    const media = mediaResponse.body[0];
    mediaId = media.id;
    assert.equal(media.original_name, fixtureName);
    assert.ok(media.audio_codec, "The imported source must retain its audio stream.");

    await browser.waitUntil(
      () => browser.execute(() => document.querySelector(".media-card video")?.readyState >= 1),
      { timeout: 30000, interval: 250, timeoutMsg: "The WebView did not load video metadata." },
    );
    const playback = await browser.execute(async () => {
      const video = document.querySelector(".media-card video");
      if (!video) throw new Error("The media player is missing.");
      video.muted = true;
      video.currentTime = 2;
      await video.play();
      await new Promise((resolve) => setTimeout(resolve, 1200));
      const result = {
        duration: video.duration,
        currentTime: video.currentTime,
        decodedAudioBytes: video.webkitAudioDecodedByteCount,
        error: video.error?.code ?? null,
      };
      video.pause();
      return result;
    });
    assert.equal(playback.error, null, "WebView playback must not report a media error.");
    assert.ok(playback.duration >= 7.9 && playback.duration <= 8.1);
    assert.ok(playback.currentTime > 2.5, "The video playhead must advance during playback.");
    assert.ok(
      Number.isFinite(playback.decodedAudioBytes) && playback.decodedAudioBytes > 0,
      "WebView2 must decode audio while playing the synthetic source.",
    );

    const seekTime = await browser.execute(async () => {
      const video = document.querySelector(".media-card video");
      video.pause();
      await new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error("The video seek timed out.")), 5000);
        video.addEventListener("seeked", () => {
          clearTimeout(timeout);
          resolve();
        }, { once: true });
        video.currentTime = 3;
      });
      return video.currentTime;
    });
    assert.ok(Math.abs(seekTime - 3) < 0.1, "The player must seek to the selected timeline position.");

    const mediaCard = await browser.$(".media-card");
    await mediaCard.$("button=Dividir no playhead e adicionar à sequência").click();
    await browser.$(".batch-panel").waitForDisplayed({ timeout: 10000 });
    assert.equal((await browser.$$(".batch-list li")).length, 2, "Splitting at the playhead must add both timeline intervals.");
    await (await browser.$(".batch-panel")).$("button=Limpar fila").click();

    execFileSync("python", [
      path.join(E2E_DIR, "seed_transcript.py"),
      mediaId,
    ], { env: process.env, windowsHide: true, stdio: "inherit" });

    await (await browser.$(".media-panel")).$("button=Fechar").click();
    await openProject();
    await browser.$(".media-card").waitForDisplayed({ timeout: 30000 });
  });

  it("exports an authenticated MP4 with synchronized captions and keeps downloads working", async () => {
    await setNumberField("Início (s)", "1");
    await setNumberField("Fim (s)", "4");
    await browser.$(".draft-save-status").waitForDisplayed({ timeout: 15000 });
    await browser.waitUntil(
      async () => (await browser.$(".draft-save-status").getText()) === "Rascunho salvo",
      { timeout: 15000, interval: 250, timeoutMsg: "The clip range draft did not save." },
    );

    let captionToggle;
    for (const label of await browser.$$(".media-card label.caption-export-toggle")) {
      if ((await label.getText()).trim().startsWith("Queimar legendas no MP4")) {
        captionToggle = await label.$("input[type='checkbox']");
        break;
      }
    }
    assert.ok(captionToggle, "The MP4 caption-burn toggle must be available.");
    if (!(await captionToggle.isSelected())) await captionToggle.click();
    assert.equal(await captionToggle.isSelected(), true);
    await (await browser.$(".media-card")).$("button=Gerar corte MP4").click();

    let clipsResponse;
    await browser.waitUntil(async () => {
      clipsResponse = await pageRequest(`/projects/${projectId}/clips`);
      return clipsResponse.status === 200 && clipsResponse.body.length > 0;
    }, { timeout: 10 * 60 * 1000, interval: 1000, timeoutMsg: "The synthetic MP4 export did not finish." });
    const clip = clipsResponse.body[0];
    clipId = clip.id;

    const subtitles = await pageRequest(`/clips/${clipId}/subtitles?format=vtt`);
    assert.equal(subtitles.status, 200, "The authenticated subtitle download must succeed.");
    assert.match(subtitles.body, /Synthetic E2E subtitle/);
    assert.match(subtitles.body, /00:00:00\.500 --> 00:00:01\.500/, "The subtitle cue must align to the exported clip's local timeline.");

    const range = await browser.execute(async (url) => {
      const response = await fetch(url, {
        credentials: "include",
        headers: { Range: "bytes=0-63" },
      });
      return { status: response.status, size: (await response.arrayBuffer()).byteLength };
    }, `${API}/media/${mediaId}/file`);
    assert.equal(range.status, 206, "Authenticated source playback must preserve HTTP Range.");
    assert.equal(range.size, 64);

    const exported = await browser.execute(async (url) => {
      const response = await fetch(url, { credentials: "include" });
      const bytes = new Uint8Array(await response.arrayBuffer());
      let binary = "";
      for (let offset = 0; offset < bytes.length; offset += 0x8000) {
        binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
      }
      return {
        status: response.status,
        size: bytes.length,
        base64: btoa(binary),
      };
    }, `${API}/clips/${clipId}/file`);
    assert.equal(exported.status, 200, "The authenticated MP4 download must succeed.");
    assert.ok(exported.size > 1000);
    writeFileSync(exportedClipPath, Buffer.from(exported.base64, "base64"));

    const exportProbe = JSON.parse(execFileSync("ffprobe", [
      "-v",
      "error",
      "-show_entries",
      "format=duration:stream=codec_type",
      "-of",
      "json",
      exportedClipPath,
    ], { encoding: "utf8", windowsHide: true }));
    const exportStreams = exportProbe.streams.map((stream) => stream.codec_type);
    assert.ok(exportStreams.includes("video"));
    assert.ok(exportStreams.includes("audio"));
    const exportDuration = Number(exportProbe.format.duration);
    assert.ok(exportDuration >= 2.8 && exportDuration <= 3.2, "The exported clip must preserve the selected 3-second interval.");

    const captionPixels = execFileSync("ffmpeg", [
      "-v",
      "error",
      "-ss",
      "0.75",
      "-i",
      exportedClipPath,
      "-vf",
      "crop=iw:ih/3:0:ih*2/3,format=gray",
      "-frames:v",
      "1",
      "-f",
      "rawvideo",
      "-pix_fmt",
      "gray",
      "pipe:1",
    ], { windowsHide: true, maxBuffer: 2 * 1024 * 1024 });
    assert.ok(captionPixels.some((pixel) => pixel > 150), "Burned captions must be visible in the synthetic black caption band.");

    const backup = await browser.execute(async (url) => {
      const response = await fetch(url, { credentials: "include" });
      const bytes = new Uint8Array(await response.arrayBuffer());
      return {
        status: response.status,
        size: bytes.length,
        signature: Array.from(bytes.subarray(0, 4)),
      };
    }, `${API}/projects/${projectId}/backup`);
    assert.equal(backup.status, 200, "The authenticated project backup download must succeed.");
    assert.ok(backup.size > 100);
    assert.deepEqual(backup.signature, [0x50, 0x4b, 0x03, 0x04], "The project backup must be a ZIP archive.");
    assert.equal(sha256File(fixturePath), fixtureDigest, "The original synthetic source must remain unchanged after export.");
  });

  it("reopens the app with its project, source, and export persisted", async () => {
    execFileSync("powershell.exe", ["-NoProfile", "-Command", `
      $appProcesses = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.Equals(
          $env:AI_VIDEO_STUDIO_E2E_APP,
          [StringComparison]::OrdinalIgnoreCase
        )
      })
      if ($appProcesses.Count -ne 1) { throw "Expected one running E2E application process." }
      $process = Get-Process -Id $appProcesses[0].ProcessId -ErrorAction Stop
      if (-not $process.CloseMainWindow()) { throw "Could not request a graceful application close." }
      if (-not $process.WaitForExit(15000)) { throw "The application did not close gracefully." }
    `], { windowsHide: true, stdio: "inherit" });
    await browser.waitUntil(async () => {
      try {
        const response = await fetch(`${API}/health`);
        await response.arrayBuffer();
        return false;
      } catch (error) {
        if (error instanceof TypeError && error.message === "fetch failed") return true;
        throw error;
      }
    }, { timeout: 30000, interval: 250, timeoutMsg: "The API sidecar remained active after closing the app." });
    await browser.reloadSession();
    await browser.$("h1").waitForDisplayed({ timeout: 90000 });
    await installFetchRecorder();
    try {
      await browser.$(".connection.online").waitForDisplayed({ timeout: 90000 });
    } catch (error) {
      const apiHealth = await fetch(`${API}/health`)
        .then((response) => response.status)
        .catch((healthError) => healthError.message);
      let browserState = "WebView state unavailable";
      try {
        browserState = JSON.stringify(await browser.execute(() => ({
          connection: document.querySelector(".connection")?.className ?? null,
          error: document.querySelector(".notice[role='alert']")?.textContent ?? null,
          events: window.__e2eFetchEvents ?? [],
        })));
      } catch (browserError) {
        browserState = browserError.message;
      }
      throw new Error(
        `The relaunched app did not connect. API health: ${apiHealth}; WebView state: ${browserState}`,
        { cause: error },
      );
    }
    const protectedRead = await pageRequest("/hardware");
    assert.equal(protectedRead.status, 200, "The relaunched app must bootstrap a fresh API session.");

    const projectsResponse = await pageRequest("/projects");
    assert.equal(projectsResponse.status, 200);
    assert.ok(projectsResponse.body.some((project) => project.id === projectId && project.name === projectName));

    await openProject();
    const mediaResponse = await pageRequest(`/projects/${projectId}/media`);
    assert.equal(mediaResponse.status, 200);
    assert.ok(mediaResponse.body.some((item) => item.id === mediaId && item.original_name === fixtureName));

    const clipsResponse = await pageRequest(`/projects/${projectId}/clips`);
    assert.equal(clipsResponse.status, 200);
    assert.ok(clipsResponse.body.some((clip) => clip.id === clipId));
    await browser.$("details.clip-preview").waitForDisplayed({ timeout: 30000 });
  });
});
