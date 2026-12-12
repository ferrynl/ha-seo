const {defineConfig, devices} = require("@playwright/test");

module.exports = defineConfig({
  testDir: ".",
  testMatch: "app.spec.cjs",
  workers: 1,
  reporter: "line",
  use: {baseURL: "http://127.0.0.1:8099"},
  projects: [
    {name: "desktop", use: {...devices["Desktop Chrome"]}},
    {name: "mobiel", use: {...devices["Pixel 7"]}},
  ],
  webServer: {
    command: "python3 -B tests/browser/fixture_server.py",
    cwd: require("node:path").resolve(__dirname, "../.."),
    url: "http://127.0.0.1:8099/api/sites",
    reuseExistingServer: false,
  },
});
