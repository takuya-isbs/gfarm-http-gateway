const { test, expect } = require("@playwright/test");
const path = require("node:path");

const gatewayURL = process.env.GFARM_HTTP_GATEWAY_URL;
const username = process.env.GFARM_HTTP_TEST_USERNAME;
const password = process.env.GFARM_HTTP_TEST_PASSWORD;
const testDirectory = process.env.GFARM_HTTP_TEST_DIRECTORY;
const clientUploadedFilename = process.env.GFARM_HTTP_CLIENT_UPLOADED_FILENAME;
const webUploadedFilename = process.env.GFARM_HTTP_WEB_UPLOADED_FILENAME;
const uploadFile = process.env.GFARM_HTTP_TEST_UPLOAD_FILE;

async function loginAndShare(page, afterLogin, redirect) {
    for (const [name, value] of Object.entries({
        gatewayURL,
        username,
        password,
        testDirectory,
        clientUploadedFilename,
        webUploadedFilename,
        uploadFile,
    })) {
        expect(value, `${name} must be set by the docker/dist test runner`).toBeTruthy();
    }

    const loginURL = redirect ? `/login?redirect=${encodeURIComponent(redirect)}` : "/login";
    await page.goto(loginURL);
    await page.locator("#oidc-btn").click();
    await page.locator("#username").fill(username);
    await page.locator("#password").fill(password);
    await page.locator("#kc-login").click();
    // Wait until Keycloak has redirected back to http-gw and the login
    // page is gone, so the next navigation does not interrupt the login.
    await page.waitForURL(
        (url) =>
            url.origin === new URL(gatewayURL).origin &&
            (redirect
                ? url.href === new URL(redirect, gatewayURL).href
                : !url.pathname.startsWith("/login"))
    );

    await afterLogin?.();

    const directoryResponsePromise = page.waitForResponse((response) => {
        return (
            response.request().method() === "GET" &&
            new URL(response.url()).pathname.includes("/dir/")
        );
    });
    await page.goto(`/#/ui${testDirectory}`);
    expect((await directoryResponsePromise).ok()).toBeTruthy();
    await expect(page.getByTestId(`row-${clientUploadedFilename}`)).toBeVisible();

    await page.locator("#upload-dropdown").click();
    await page.getByTestId("upload-file").click();
    const uploadResponse = page.waitForResponse((response) => {
        return (
            response.request().method() === "PUT" &&
            new URL(response.url()).pathname.includes("/file/")
        );
    });
    await page
        .locator('input[type="file"][multiple]:not([webkitdirectory])')
        .setInputFiles(path.resolve(uploadFile));
    expect((await uploadResponse).ok()).toBeTruthy();
    const uploadTask = page
        .locator('[data-testid="progress-view"]')
        .locator('[data-testid^="progress-card-upload"]');
    await expect(uploadTask).toBeVisible();
    await expect(uploadTask.locator(".badge")).toHaveText("completed", {
        timeout: 30_000,
    });
}

// ID: E2E-AUTH-002
test("real Keycloak login and Gfarm file sharing with gfarm-http", async ({ page }) => {
    await loginAndShare(page);
});

// ID: E2E-AUTH-003
test(
    "stateless HTTPS login uses chunked cookies and disables archives",
    { tag: "@stateless" },
    async ({ page }) => {
        expect(new URL(gatewayURL).protocol).toBe("https:");
        // The login redirect is stored in the signed session, which lets this
        // test force cookie splitting independently of Keycloak's token size.
        const redirect = `/#cookie-chunk-test-${"x".repeat(3200)}`;
        await loginAndShare(
            page,
            async () => {
                const cookies = await page.context().cookies(gatewayURL);
                const chunks = cookies.filter(({ name }) => /^session\.\d+$/.test(name));
                expect(chunks.length).toBeGreaterThan(1);
                expect(chunks.every(({ httpOnly }) => httpOnly)).toBe(true);

                const userInfo = await page.request.get("/user_info");
                expect(userInfo.ok()).toBe(true);
                const { loginname, stateless_mode, csrf_token } = await userInfo.json();
                expect(loginname).toBeTruthy();
                expect(stateless_mode).toBe(true);
                expect(csrf_token).toBeTruthy();
                const headers = { "X-CSRF-Token": csrf_token };
                const zip = await page.request.post("/zip", {
                    headers,
                    form: { paths: `${testDirectory}/${clientUploadedFilename}` },
                });
                const archive = await page.request.post("/gfptar", {
                    headers,
                    data: {
                        command: "c",
                        basedir: testDirectory,
                        source: [clientUploadedFilename],
                        outdir: testDirectory,
                        options: [],
                    },
                });
                for (const response of [zip, archive]) {
                    expect(response.status()).toBe(403);
                    expect((await response.json()).detail).toContain("disabled in stateless mode");
                }
            },
            redirect
        );
    }
);
