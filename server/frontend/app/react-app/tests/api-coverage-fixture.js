const fs = require("fs");
const path = require("path");
const { test: baseTest, expect } = require("@playwright/test");
const { RAW_COVERAGE_DIR, isUiCoverageEnabled } = require("./ui-coverage-reporter");

const API_ORIGIN = process.env.GFARM_HTTP_API_ORIGIN || "http://localhost:8080";
const OUTPUT_PREFIX = "GFARM_HTTP_API_REQUEST ";
let coverageFileSeq = 0;

function trackApiRequests(page) {
    page.on("request", (request) => {
        const url = new URL(request.url());
        if (url.origin !== API_ORIGIN) return;

        const query = {};
        for (const name of new Set(url.searchParams.keys())) {
            query[name] = url.searchParams.getAll(name);
        }
        process.stdout.write(
            `${OUTPUT_PREFIX}${JSON.stringify({
                client: "webui",
                method: request.method(),
                path: url.pathname,
                query,
            })}\n`
        );
    });
}

function isSrcModuleUrl(rawUrl) {
    try {
        const parsed = new URL(rawUrl);
        return parsed.pathname.startsWith("/src/") && /\.(js|jsx|mjs|cjs)$/.test(parsed.pathname);
    } catch {
        return false;
    }
}

const test = baseTest.extend({
    captureApiRequests: [
        async ({ context, browserName }, use) => {
            context.on("page", trackApiRequests);
            for (const page of context.pages()) trackApiRequests(page);

            const collectUiCoverage = browserName === "chromium" && isUiCoverageEnabled();
            const trackedCoveragePages = new Set();

            const startCoverageOnPage = async (page) => {
                if (!collectUiCoverage || trackedCoveragePages.has(page)) return;
                trackedCoveragePages.add(page);
                try {
                    await page.coverage.startJSCoverage({ resetOnNavigation: false });
                } catch {
                    trackedCoveragePages.delete(page);
                }
            };

            if (collectUiCoverage) {
                context.on("page", (page) => {
                    void startCoverageOnPage(page);
                });
                for (const page of context.pages()) {
                    await startCoverageOnPage(page);
                }
            }

            await use();

            if (collectUiCoverage) {
                const collectedEntries = [];
                for (const page of trackedCoveragePages) {
                    if (page.isClosed()) continue;
                    try {
                        const entries = await page.coverage.stopJSCoverage();
                        for (const entry of entries) {
                            if (!isSrcModuleUrl(entry.url) || !entry.source) continue;
                            collectedEntries.push({
                                url: entry.url,
                                source: entry.source,
                                functions: entry.functions,
                            });
                        }
                    } catch {
                        // Ignore pages closed during test teardown.
                    }
                }
                if (collectedEntries.length > 0) {
                    fs.mkdirSync(RAW_COVERAGE_DIR, { recursive: true });
                    coverageFileSeq += 1;
                    const outFile = path.join(
                        RAW_COVERAGE_DIR,
                        `${process.pid}-${coverageFileSeq}.json`
                    );
                    fs.writeFileSync(outFile, JSON.stringify(collectedEntries));
                }
            }
        },
        { auto: true },
    ],
});

module.exports = { test, expect, trackApiRequests };
