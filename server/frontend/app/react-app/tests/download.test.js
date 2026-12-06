const { test, expect } = require("./api-coverage-fixture");
const fs = require("fs");
const AdmZip = require("adm-zip");

const {
    setupApiMocks,
    clickMenuItemFromView,
    clickMenuItemFromMenu,
    checkItem,
    FRONTEND_URL,
    ROUTE_STORAGE,
    ZIPNAME,
    API_URL,
    ROUTE_DOWNLOAD,
} = require("./test_func");

let mockState = null;

// === Tests ===
test.beforeEach(async ({ context }) => {
    mockState = await setupApiMocks(context);
});

test.afterEach(() => {
    expect(mockState.unhandledRequests).toEqual([]);
});

// ID: WEB-DL-001
test("Downloads a single file from the context menu", async ({ page, browserName }) => {
    // Playwright WebKit does not emit the download event for mocked downloads.
    test.skip(
        browserName === "webkit",
        "Playwright WebKit does not emit download event for mocked downloads"
    );
    const currentDirectory = "/documents";
    const testFileName = "meeting_notes.txt";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const downloadPromise = page.waitForEvent("download");
    await clickMenuItemFromView(page, testFileName, "download");
    const download = await downloadPromise;

    expect(download.suggestedFilename()).toBe(testFileName);

    const downloadPath = await download.path();
    const fileContent = fs.readFileSync(downloadPath, "utf8");
    expect(fileContent).toContain(testFileName);
    expect(fs.statSync(downloadPath).size).toBeGreaterThan(0);
});

// ID: WEB-DL-002
test("Downloads multiple selected files as a ZIP from the actions menu", async ({
    page,
    browserName,
}) => {
    // Playwright WebKit does not emit the download event for mocked form.submit() POST /zip.
    test.skip(
        browserName === "webkit",
        "Playwright WebKit does not emit download event for mocked form.submit() POST /zip"
    );
    const currentDirectory = "/documents";
    const filesToDownload = ["report.docx", "meeting_notes.txt"];

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    for (const fileName of filesToDownload) {
        await checkItem(page, fileName);
    }

    const downloadPromise = page.waitForEvent("download");
    await clickMenuItemFromMenu(page, "download");
    const download = await downloadPromise;

    expect(download.suggestedFilename()).toBe(ZIPNAME);

    const zip = new AdmZip(await download.path());
    const entryNames = zip.getEntries().map((entry) => entry.entryName);
    for (const fileName of filesToDownload) {
        expect(entryNames).toContain(fileName);
    }
});

// ID: WEB-DL-003
test("Downloads a single directory as a ZIP from the context menu", async ({
    page,
    browserName,
}) => {
    // Playwright WebKit does not emit the download event for mocked form.submit() POST /zip.
    test.skip(
        browserName === "webkit",
        "Playwright WebKit does not emit download event for mocked form.submit() POST /zip"
    );
    const currentDirectory = "/documents";
    const testDirectoryName = "presentations";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const zipReqPromise = page.waitForRequest(
        (req) => req.method() === "POST" && req.url().endsWith("/zip")
    );
    const downloadPromise = page.waitForEvent("download");
    await clickMenuItemFromView(page, testDirectoryName, "download");
    const [zipReq, download] = await Promise.all([zipReqPromise, downloadPromise]);
    expect(zipReq.postData() || "").toContain("csrf_token=");

    expect(download.suggestedFilename()).toBe(ZIPNAME);

    const zip = new AdmZip(await download.path());
    const entryNames = zip.getEntries().map((entry) => entry.entryName);
    expect(entryNames).toContain(testDirectoryName + "/");
});

// ID: WEB-DL-004
test("Downloads multiple directories as a ZIP from the actions menu", async ({
    page,
    browserName,
}) => {
    // Playwright WebKit does not emit the download event for mocked form.submit() POST /zip.
    test.skip(
        browserName === "webkit",
        "Playwright WebKit does not emit download event for mocked form.submit() POST /zip"
    );
    const rootPath = "/";
    const dirsToDownload = ["documents", "images"];

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${rootPath}`);

    for (const dirName of dirsToDownload) {
        await checkItem(page, dirName);
    }

    const downloadPromise = page.waitForEvent("download");
    await clickMenuItemFromMenu(page, "download");
    const download = await downloadPromise;

    expect(download.suggestedFilename()).toBe(ZIPNAME);

    const zip = new AdmZip(await download.path());
    const entryNames = zip.getEntries().map((entry) => entry.entryName);
    for (const dirName of dirsToDownload) {
        expect(entryNames).toContain(dirName + "/");
    }
});

// ID: WEB-DL-005
test("Downloads an empty file with 0 bytes", async ({ page, browserName }) => {
    // Playwright WebKit does not emit the download event for mocked downloads.
    test.skip(
        browserName === "webkit",
        "Playwright WebKit does not emit download event for mocked downloads"
    );
    const currentDirectory = "/error_test";
    const emptyFileName = "empty_file.txt";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const downloadPromise = page.waitForEvent("download");
    await clickMenuItemFromView(page, emptyFileName, "download");
    const download = await downloadPromise;

    expect(download.suggestedFilename()).toBe(emptyFileName);

    const downloadPath = await download.path();
    expect(fs.statSync(downloadPath).size).toBe(0);
});

// ID: WEB-DL-006
test("Displays an error when trying to download a nonexistent file", async ({ page }) => {
    const currentDirectory = "/error_test";
    const testFileName = "deleted_file.txt";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    await clickMenuItemFromView(page, testFileName, "download");

    await expect(page.locator("body")).toContainText("File not found");
});

// ID: WEB-DL-007
test("Downloads a file with Japanese and space in its name via ZIP", async ({
    page,
    browserName,
}) => {
    test.skip(
        browserName === "webkit",
        "Playwright WebKit does not emit download event for mocked form.submit() POST /zip"
    );
    const specialName = "日本語 ファイル.txt";
    const currentDirectory = "/documents";

    await page.route(`${API_URL}/dir/documents*`, async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body:
                JSON.stringify({
                    name: specialName,
                    path: `${currentDirectory}/${specialName}`,
                    type: "file",
                    size: 10,
                    mode: "0644",
                    user: "user1",
                    group: "group1",
                    mtime: 1717232400,
                }) + "\n",
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);
    await checkItem(page, specialName);

    let zipPostData = "";
    const zipRequestPromise = page.waitForRequest((req) => {
        if (req.url() === `${API_URL}/zip` && req.method() === "POST") {
            zipPostData = req.postData() || "";
            return true;
        }
        return false;
    });

    const downloadPromise = page.waitForEvent("download");
    await clickMenuItemFromMenu(page, "download");
    await Promise.all([zipRequestPromise, downloadPromise]);

    const params = new URLSearchParams(zipPostData);
    expect(params.getAll("paths")).toContain(`${currentDirectory}/${specialName}`);
});

// ID: WEB-DL-008
test("Fetches the target file when visiting the #download route", async ({ page }) => {
    const responsePromise = page.waitForResponse(
        (res) => res.url().includes("/file/documents/report.docx") && res.status() === 200
    );
    await page.goto(`${FRONTEND_URL}/#${ROUTE_DOWNLOAD}/documents/report.docx`);
    const response = await responsePromise;
    expect(response.ok()).toBe(true);
});
