const { test, expect } = require("./api-coverage-fixture");

const {
    setupApiMocks,
    clickMenuItemFromView,
    FRONTEND_URL,
    ROUTE_STORAGE,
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

// ID: WEB-URL-001
test("Displays the WebUI link in the URL tab", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    await clickMenuItemFromView(page, targetFile, "url");

    const urltab = page.locator('[data-testid="url-tab"]');
    const input = urltab.locator("#webui-path-input");
    await expect(input).toBeVisible();
    await expect(input).toHaveValue(
        `${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}/${targetFile}`
    );
});

// ID: WEB-URL-002
test("Displays the download link and allow access to the file via URL", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    await clickMenuItemFromView(page, targetFile, "url");

    const urltab = page.locator('[data-testid="url-tab"]');
    const input = urltab.locator("#download-path-input");
    await expect(input).toBeVisible();
    await expect(input).toHaveValue(
        `${FRONTEND_URL}/#${ROUTE_DOWNLOAD}${currentDirectory}/${targetFile}`
    );

    await page.goto(`${FRONTEND_URL}/#${ROUTE_DOWNLOAD}${currentDirectory}/${targetFile}`);
    await expect(page.locator("body")).toContainText(
        `This is the content of ${currentDirectory}/${targetFile}.`
    );
});

// ID: WEB-URL-003
test("Displays the API resource URL for the selected file", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    await clickMenuItemFromView(page, targetFile, "url");

    const urltab = page.locator('[data-testid="url-tab"]');
    const input = urltab.locator("#resource-path-input");
    await expect(input).toBeVisible();
    await expect(input).toHaveValue(`${FRONTEND_URL}/file${currentDirectory}/${targetFile}`);
});

// ID: WEB-URL-004
test("Copies WebUI URL when Copy button is clicked", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";

    await page.addInitScript(() => {
        Object.defineProperty(navigator, "clipboard", {
            value: {
                writeText: (text) => {
                    window.__copiedText = text;
                    return Promise.resolve();
                },
            },
            configurable: true,
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    await clickMenuItemFromView(page, targetFile, "url");

    const urltab = page.locator('[data-testid="url-tab"]');
    const copyButton = urltab.getByRole("button", { name: "Copy" }).first();
    await copyButton.click();

    await expect(urltab.getByRole("button", { name: "Copied!" })).toBeVisible();
    const copied = await page.evaluate(() => window.__copiedText);
    expect(copied).toBe(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}/${targetFile}`);
});

// ID: WEB-URL-005
test("Hides download and API resource URLs for directories", async ({ page }) => {
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);

    await clickMenuItemFromView(page, "documents", "url");

    const urltab = page.locator('[data-testid="url-tab"]');
    await expect(urltab.locator("#webui-path-input")).toBeVisible();
    await expect(urltab.locator("#download-path-input")).not.toBeVisible();
    await expect(urltab.locator("#resource-path-input")).not.toBeVisible();
});

// ID: WEB-URL-006
test("Supports gfarm://host:port/... paths in breadcrumbs and URL tab", async ({ page }) => {
    const gfarmRoot = "gfarm://mds.example.org:601";
    const remoteDir = `${gfarmRoot}/documents`;
    const targetFile = "report.docx";

    await page.route("**/dir/**", async (route) => {
        const url = new URL(route.request().url());
        if (url.pathname.includes("mds.example.org")) {
            return route.fulfill({
                status: 200,
                contentType: "application/x-ndjson",
                body:
                    JSON.stringify({
                        name: targetFile,
                        path: `${remoteDir}/${targetFile}`,
                        is_file: true,
                        is_dir: false,
                        is_sym: false,
                        size: 128,
                        mtime: 1700000000,
                        mode: "0644",
                    }) + "\n",
            });
        }
        return route.fallback();
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/.gfarm/mds.example.org:601/documents`);

    const breadcrumb = page.locator('nav[aria-label="breadcrumb"]');
    await expect(breadcrumb).toContainText(`${gfarmRoot}/`);
    await breadcrumb.getByRole("button", { name: `${gfarmRoot}/` }).click();
    await expect(page).toHaveURL(/#\/ui\/\.gfarm\/mds\.example\.org:601$/);

    // Keep accepting legacy gfarm:// URLs in the hash fragment.
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/${remoteDir}`);
    await expect(breadcrumb).toContainText(`${gfarmRoot}/`);
    await clickMenuItemFromView(page, targetFile, "url");

    const dotGfarmFile = `.gfarm/mds.example.org:601/documents/${targetFile}`;
    const urltab = page.locator('[data-testid="url-tab"]');
    await expect(urltab.locator("#webui-path-input")).toHaveValue(
        `${FRONTEND_URL}/#${ROUTE_STORAGE}/${dotGfarmFile}`
    );
    await expect(urltab.locator("#download-path-input")).toHaveValue(
        `${FRONTEND_URL}/#${ROUTE_DOWNLOAD}/${dotGfarmFile}`
    );
    await expect(urltab.locator("#resource-path-input")).toHaveValue(
        `${FRONTEND_URL}/file/${dotGfarmFile}`
    );
});
