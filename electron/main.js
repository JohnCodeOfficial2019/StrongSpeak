// StrongSpeak desktop shell: spawns the ssp local UI server and shows it in a
// real window. Requires the `ssp` CLI on PATH (pipx install strongspeak), or
// STRONGSPEAK_SSP=/path/to/ssp.
const { app, BrowserWindow, dialog } = require("electron");
const { spawn } = require("child_process");
const http = require("http");

const PORT = Number(process.env.STRONGSPEAK_PORT || 8765);
const URL = `http://127.0.0.1:${PORT}`;
const SSP = process.env.STRONGSPEAK_SSP || "ssp";

let server = null; // only the process WE spawned — never kill servers we attached to

function serverUp() {
  return new Promise((resolve) => {
    const req = http.get(URL + "/api/state", { timeout: 1500 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

async function ensureServer() {
  if (await serverUp()) return true; // an `ssp ui` is already running — attach
  console.log("ssp-app: spawning", SSP, "ui --no-browser --port", PORT);
  server = spawn(SSP, ["ui", "--no-browser", "--port", String(PORT)], {
    stdio: "ignore",
    detached: false,
  });
  server.on("error", (e) => console.log("ssp-app: spawn error", e.message));
  for (let i = 0; i < 80; i++) {
    if (await serverUp()) return true;
    if (server.exitCode !== null) break;
    await new Promise((r) => setTimeout(r, 250));
  }
  return false;
}

app.whenReady().then(async () => {
  const ok = await ensureServer();
  const win = new BrowserWindow({
    width: 1180,
    height: 780,
    minwidth: 800,
    minheight: 560,
    title: "StrongSpeak",
    backgroundColor: "#0b0d12",
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false },
  });
  if (!ok) {
    dialog.showErrorBox(
      "StrongSpeak",
      "Could not reach the ssp local server on port " + PORT + ".\n\n" +
      "Install the CLI first:\n    pipx install strongspeak\n" +
      "or point STRONGSPEAK_SSP at your ssp binary."
    );
    app.quit();
    return;
  }
  win.loadURL(URL);
  win.on("closed", () => app.quit());
});

app.on("before-quit", () => {
  if (server && server.exitCode === null) server.kill();
});

app.on("window-all-closed", () => app.quit());
