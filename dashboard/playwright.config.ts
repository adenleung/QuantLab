import {defineConfig,devices} from "@playwright/test";
export default defineConfig({
 testDir:"./e2e",timeout:120000,fullyParallel:false,retries:0,workers:1,reporter:"list",
 use:{baseURL:"http://127.0.0.1:3110",trace:"retain-on-failure",screenshot:"only-on-failure",timezoneId:"UTC",locale:"en-US"},
 expect:{toHaveScreenshot:{animations:"disabled",maxDiffPixelRatio:.01}},
 projects:[{name:"desktop",use:{...devices["Desktop Chrome"]}},{name:"tablet",use:{viewport:{width:820,height:1180}}},{name:"mobile",use:{viewport:{width:390,height:844}}}],
 webServer:{command:"npm run start -- --port 3110",url:"http://127.0.0.1:3110/overview",reuseExistingServer:false,timeout:120000}
});
