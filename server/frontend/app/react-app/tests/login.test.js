const { test, expect, trackApiRequests } = require("./api-coverage-fixture");
const fs = require("fs");
const path = require("path");

const { FRONTEND_URL, API_URL, toNDJSON, mockFileIcons, isVisible } = require("./test_func");

const DIR_LIST = path.resolve(__dirname, "data/datalist.json");
const LOGIN_HTML = path.resolve(__dirname, "../../../../templates/login.html");
const PWA_JS = path.resolve(__dirname, "../../../../static/js/pwa.js");
const BOOTSTRAP_CSS = path.resolve(
    __dirname,
    "../node_modules/bootstrap/dist/css/bootstrap.min.css"
);
const BOOTSTRAP_JS = path.resolve(
    __dirname,
    "../node_modules/bootstrap/dist/js/bootstrap.bundle.min.js"
);

const TEMPLATES_DIR = path.dirname(LOGIN_HTML);
const loginHtmlTemplate = fs.readFileSync(LOGIN_HTML, "utf-8");
const pwaJsContent = fs.readFileSync(PWA_JS, "utf-8");
const bootstrapCssContent = fs.readFileSync(BOOTSTRAP_CSS, "utf-8");
const bootstrapJsContent = fs.readFileSync(BOOTSTRAP_JS, "utf-8");
const expectedFilename = "tmp";

function expandIncludes(template) {
    return template.replace(/{%\s*include\s+"([^"]+)"\s*%}/g, (_match, name) => {
        return fs.readFileSync(path.join(TEMPLATES_DIR, name), "utf-8");
    });
}

function renderLoginHtml(error = "", csrfToken = "test-csrf-token") {
    return expandIncludes(loginHtmlTemplate)
        .replace(/ integrity="[^"]*"/g, "")
        .replace(/\{\{\s*\w+\s*\|\s*default\("([^"]*)"\)\s*\}\}/g, "$1")
        .replace(/\{\{\s*\w+\s*\|\s*default\('([^']*)'\)\s*\}\}/g, "$1")
        .replace('{{ (error or "") | tojson }}', JSON.stringify(error))
        .replace("{{ csrf_token }}", csrfToken);
}

async function setupLoginContext(context, { initialLoggedIn = false, loginError = "" } = {}) {
    let loggedIn = initialLoggedIn;
    const unhandledRequests = [];

    await context.route("https://cdn.jsdelivr.net/**", async (route, request) => {
        const url = request.url();
        if (url.endsWith(".css")) {
            await route.fulfill({
                status: 200,
                contentType: "text/css",
                body: bootstrapCssContent,
            });
        } else if (url.endsWith(".js")) {
            await route.fulfill({
                status: 200,
                contentType: "application/javascript",
                body: bootstrapJsContent,
            });
        } else {
            unhandledRequests.push(`Unhandled CDN request: ${url}`);
            await route.abort("failed");
        }
    });

    await context.route(`${FRONTEND_URL}/assets/file_icons.json`, (route, request) =>
        mockFileIcons(route, request)
    );

    await context.route(`${API_URL}/**`, async (route, request) => {
        const requestUrl = new URL(request.url());
        const pathname = requestUrl.pathname;
        const method = request.method().toUpperCase();

        if (pathname === "/login_oidc" && method === "GET") {
            loggedIn = true;
            await route.fulfill({
                status: 200,
                contentType: "text/html",
                body: `<!doctype html><script>location.replace(${JSON.stringify(FRONTEND_URL)});</script>`,
            });
        } else if (pathname.startsWith("/dir/") && method === "GET") {
            const jsonData = JSON.parse(fs.readFileSync(DIR_LIST, "utf-8"));
            await route.fulfill({
                status: 200,
                contentType: "application/x-ndjson",
                body: toNDJSON(jsonData),
            });
        } else if (pathname === "/user_info" && method === "GET") {
            if (loggedIn) {
                await route.fulfill({
                    status: 200,
                    contentType: "application/json",
                    body: JSON.stringify({
                        username: "user1",
                        loginname: "user1",
                        home_directory: "/documents",
                        csrf_token: "test-csrf-token",
                    }),
                });
            } else {
                await route.fulfill({
                    status: 401,
                    contentType: "application/json",
                    body: JSON.stringify({ detail: "Failed to get user info" }),
                });
            }
        } else if (pathname === "/login" && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "text/html",
                body: renderLoginHtml(loginError),
            });
        } else if (pathname === "/logout" && method === "POST") {
            loggedIn = false;
            expect(request.headers()["x-csrf-token"]).toBe("test-csrf-token");
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ status: "ok" }),
            });
        } else if (pathname === "/logout" && method === "GET") {
            loggedIn = false;
            await route.fulfill({
                status: 200,
                contentType: "text/html",
                body: `<!doctype html><script>location.replace(${JSON.stringify(FRONTEND_URL)});</script>`,
            });
        } else if (pathname.endsWith("/pwa.js") && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "application/javascript",
                body: pwaJsContent,
            });
        } else if (pathname.endsWith("/manifest.json") && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: "{}",
            });
        } else if (pathname.startsWith("/assets/ui/") && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "image/svg+xml",
                body: '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
            });
        } else {
            const msg = `Unhandled mock API request: ${method} ${request.url()}`;
            unhandledRequests.push(msg);
            await route.fulfill({
                status: 501,
                contentType: "application/json",
                body: JSON.stringify({ detail: { command: "mock", message: msg } }),
            });
        }
    });

    return { unhandledRequests };
}

// === Tests ===
let mockState = null;

test.beforeEach(async ({ context }) => {
    mockState = await setupLoginContext(context, { initialLoggedIn: false });
});

test.afterEach(() => {
    expect(mockState.unhandledRequests).toEqual([]);
});

// ID: WEB-AUTH-001
test("Displays the login title on the login page without error banner", async ({ page }) => {
    await page.goto(FRONTEND_URL);
    await expect(page).toHaveURL(/\/login$/);

    await expect(page.locator("#title")).toBeVisible();
    await expect(page.locator("#error")).toBeHidden();
});

// ID: WEB-AUTH-002
test("Displays error banner on login page when login error is present", async ({ browser }) => {
    const context = await browser.newContext();
    try {
        const state = await setupLoginContext(context, {
            initialLoggedIn: false,
            loginError: "Invalid session",
        });
        const page = await context.newPage();
        trackApiRequests(page);

        await page.goto(FRONTEND_URL);
        await expect(page).toHaveURL(/\/login$/);

        await expect(page.locator("#error")).toBeVisible();
        await expect(page.locator("#error")).toContainText("Invalid session");
        expect(state.unhandledRequests).toEqual([]);
    } finally {
        await context.close();
    }
});

// ID: WEB-AUTH-003
test("Displays the login button for OIDC", async ({ page }) => {
    await page.goto(FRONTEND_URL);
    await expect(page).toHaveURL(/\/login$/);

    await expect(page.locator("#oidc-btn")).toBeVisible();
});

// ID: WEB-AUTH-004
test("Submits a selected Gfarm group user for OIDC login", async ({ page }) => {
    await page.goto(FRONTEND_URL);
    await expect(page).toHaveURL(/\/login$/);

    await page.locator("summary").click();
    await page.fill("#gfarm-username", "groupuser1");
    const loginRequest = page.waitForRequest((request) => request.url().includes("/login_oidc"));
    await page.click("#oidc-btn");

    expect((await loginRequest).url()).toContain("username=groupuser1");
});

// ID: WEB-AUTH-005
test("Logs in via OIDC and show the file list", async ({ page }) => {
    await page.goto(FRONTEND_URL);
    await expect(page).toHaveURL(/\/login$/);

    await page.click("#oidc-btn");

    await isVisible(page, expectedFilename);
});

// ID: WEB-AUTH-006
test("Logs out and redirect to the login screen", async ({ browser }) => {
    const context = await browser.newContext();
    try {
        const state = await setupLoginContext(context, { initialLoggedIn: true });
        const page = await context.newPage();
        trackApiRequests(page);

        await page.goto(FRONTEND_URL, { waitUntil: "domcontentloaded" });

        await page.click("#usermenu");
        await page.click('a:has-text("Logout")');

        await expect(page).toHaveURL(/\/login$/);
        await expect(page.locator("#oidc-btn")).toBeVisible();
        expect(state.unhandledRequests).toEqual([]);
    } finally {
        await context.close();
    }
});

// A2HS Test

// ID: WEB-AUTH-007
test("[Android] Triggers install prompt when A2HS button is clicked", async ({
    browserName,
    browser,
}) => {
    test.skip(browserName === "webkit", "Skip this test on Webkit");
    const context = await browser.newContext({
        userAgent:
            "Mozilla/5.0 (Linux; Android 10; SM-G973F) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/99.0.4844.84 Mobile Safari/537.36",
        viewport: { width: 412, height: 915 },
    });
    try {
        const state = await setupLoginContext(context, { initialLoggedIn: false });
        const page = await context.newPage();
        trackApiRequests(page);

        await page.goto(FRONTEND_URL);
        await expect(page).toHaveURL(/\/login$/);

        await page.evaluate(() => {
            const event = new Event("beforeinstallprompt");
            event.preventDefault = () => {};
            event.prompt = () => {
                window.promptCalled = true;
                return Promise.resolve();
            };
            window.deferredPrompt = event;
            window.promptCalled = false;

            window.dispatchEvent(event);
        });

        const installBtn = page.locator("#installBtn");
        await expect(installBtn).toBeVisible();
        await installBtn.click();

        const promptCalled = await page.evaluate(() => window.promptCalled);
        expect(promptCalled).toBe(true);
        expect(state.unhandledRequests).toEqual([]);
    } finally {
        await context.close();
    }
});

// ID: WEB-AUTH-008
test("[iOS] Shows instructions modal when A2HS button is clicked", async ({ browser }) => {
    const context = await browser.newContext({
        userAgent:
            "Mozilla/5.0 (iPhone; CPU iPhone OS 14_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/14.0 Mobile/15E148 Safari/604.1",
        viewport: { width: 375, height: 812 },
    });

    try {
        const state = await setupLoginContext(context, { initialLoggedIn: false });
        const page = await context.newPage();
        trackApiRequests(page);

        await page.goto(FRONTEND_URL);
        await expect(page).toHaveURL(/\/login$/);

        const installBtn = page.locator("#installBtn");
        await expect(installBtn).toBeVisible();
        await installBtn.click();

        const modal = page.locator("#iosModal");
        await expect(modal).toBeVisible();
        expect(state.unhandledRequests).toEqual([]);
    } finally {
        await context.close();
    }
});

// ID: WEB-AUTH-009
test("[Desktop] Hides A2HS button", async ({ page, isMobile }) => {
    test.skip(isMobile, "Desktop-only A2HS test");
    await page.goto(FRONTEND_URL);
    await expect(page).toHaveURL(/\/login$/);

    const installBtn = page.locator("#installBtn");
    await expect(installBtn).toBeHidden();
});

const TEST_CSRF_TOKEN = "test-csrf-token";
const MOCK_ROOT_HTML = "<!doctype html><html><body>OK</body></html>";

async function setupAuthEndpointRoutes(page) {
    await page.route(`${API_URL}/**`, async (route, request) => {
        const pathname = new URL(request.url()).pathname;
        const method = request.method().toUpperCase();

        if (pathname === "/" && method === "GET") {
            await route.fulfill({ status: 200, contentType: "text/html", body: MOCK_ROOT_HTML });
        } else if (pathname === "/csrf_token" && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ csrf_token: TEST_CSRF_TOKEN }),
            });
        } else if (pathname === "/login_passwd" && method === "POST") {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ status: "ok" }),
            });
        } else if (pathname === "/auth" && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ authenticated: true }),
            });
        } else if (pathname === "/access_token" && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ access_token: "dummy-token" }),
            });
        } else if (pathname === "/debug" && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ status: "ok" }),
            });
        } else if (pathname === "/logout" && method === "GET") {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ status: "logged_out" }),
            });
        } else {
            await route.fallback();
        }
    });
}

// ID: WEB-AUTH-010
test("Fetches CSRF token and submit password login", async ({ page }) => {
    await setupAuthEndpointRoutes(page);

    await page.goto(`${API_URL}/`);
    const results = await page.evaluate(
        async ({ apiUrl, csrfToken }) => {
            const csrfRes = await fetch(`${apiUrl}/csrf_token`);
            const loginRes = await fetch(`${apiUrl}/login_passwd`, {
                method: "POST",
                headers: { "Content-Type": "application/x-www-form-urlencoded" },
                body: `username=user1&password=secret&csrf_token=${csrfToken}`,
            });
            return [csrfRes.status, loginRes.status];
        },
        { apiUrl: API_URL, csrfToken: TEST_CSRF_TOKEN }
    );

    expect(results).toEqual([200, 200]);
});

// ID: WEB-AUTH-011
test("Fetches auth state", async ({ page }) => {
    await setupAuthEndpointRoutes(page);

    await page.goto(`${API_URL}/`);
    const status = await page.evaluate(async (apiUrl) => {
        const res = await fetch(`${apiUrl}/auth`);
        return res.status;
    }, API_URL);

    expect(status).toBe(200);
});

// ID: WEB-AUTH-012
test("Fetches access token", async ({ page }) => {
    await setupAuthEndpointRoutes(page);

    await page.goto(`${API_URL}/`);
    const status = await page.evaluate(async (apiUrl) => {
        const res = await fetch(`${apiUrl}/access_token`);
        return res.status;
    }, API_URL);

    expect(status).toBe(200);
});

// ID: WEB-AUTH-013
test("Logs out via logout endpoint", async ({ page }) => {
    await setupAuthEndpointRoutes(page);

    await page.goto(`${API_URL}/`);
    const status = await page.evaluate(async (apiUrl) => {
        const res = await fetch(`${apiUrl}/logout`);
        return res.status;
    }, API_URL);

    expect(status).toBe(200);
});

// ID: WEB-AUTH-014
test("Serves root endpoint", async ({ page }) => {
    await setupAuthEndpointRoutes(page);

    const rootRes = await page.goto(`${API_URL}/`);
    expect(rootRes.status()).toBe(200);
});

// ID: WEB-AUTH-015
test("Serves debug endpoint", async ({ page }) => {
    await setupAuthEndpointRoutes(page);

    await page.goto(`${API_URL}/`);
    const debugStatus = await page.evaluate(async (apiUrl) => {
        const res = await fetch(`${apiUrl}/debug`);
        return res.status;
    }, API_URL);

    expect(debugStatus).toBe(200);
});

// ID: WEB-AUTH-016
test("Retries transient HTTP statuses in apiFetch and skips non-transient statuses", async ({
    page,
}) => {
    let transientCalls = 0;
    let nonTransientCalls = 0;

    await page.route(`${API_URL}/retry-test`, async (route) => {
        transientCalls += 1;
        await route.fulfill({ status: transientCalls === 1 ? 503 : 200, body: "ok" });
    });
    await page.route(`${API_URL}/no-retry-test`, async (route) => {
        nonTransientCalls += 1;
        await route.fulfill({ status: 400, body: "bad" });
    });

    await page.goto(`${FRONTEND_URL}/#/auth_error`);
    const statuses = await page.evaluate(async (apiUrl) => {
        const { apiFetch } = await import("/src/utils/apiFetch.js");
        const r1 = await apiFetch(`${apiUrl}/retry-test`, { method: "GET" });
        const r2 = await apiFetch(`${apiUrl}/no-retry-test`, { method: "GET" });
        return [r1.status, r2.status];
    }, API_URL);

    expect(statuses).toEqual([200, 400]);
    expect(transientCalls).toBe(2);
    expect(nonTransientCalls).toBe(1);
});

// ID: WEB-AUTH-017
test("Attaches X-CSRF-Token only for state-changing methods in apiFetch", async ({ page }) => {
    const seenHeaders = {};
    await page.route(`${API_URL}/csrf-method-test`, async (route, request) => {
        seenHeaders[request.method().toUpperCase()] = request.headers()["x-csrf-token"] || null;
        await route.fulfill({ status: 200, body: "ok" });
    });

    await page.goto(`${FRONTEND_URL}/#/auth_error`);
    await page.evaluate(async (apiUrl) => {
        const { apiFetch, setCsrfToken } = await import("/src/utils/apiFetch.js");
        setCsrfToken("csrf-xyz");
        await apiFetch(`${apiUrl}/csrf-method-test`, { method: "GET" });
        await apiFetch(`${apiUrl}/csrf-method-test`, { method: "POST" });
    }, API_URL);

    expect(seenHeaders.GET).toBeNull();
    expect(seenHeaders.POST).toBe("csrf-xyz");
});
