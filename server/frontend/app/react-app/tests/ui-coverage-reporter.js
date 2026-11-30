const fs = require("fs");
const path = require("path");
const v8ToIstanbul = require("v8-to-istanbul");
const { createCoverageMap } = require("istanbul-lib-coverage");
const istanbulReport = require("istanbul-lib-report");
const reports = require("istanbul-reports");

const REACT_APP_DIR = path.resolve(__dirname, "..");
const COVERAGE_DIR = path.join(REACT_APP_DIR, "coverage");
const RAW_COVERAGE_DIR = path.join(COVERAGE_DIR, ".raw");
const SRC_DIR = path.join(REACT_APP_DIR, "src");

function isUiCoverageEnabled() {
    return process.env.GFARM_HTTP_UI_COVERAGE !== "0";
}

function resolveSourceFile(entryUrl) {
    let parsedUrl;
    try {
        parsedUrl = new URL(entryUrl);
    } catch {
        return null;
    }
    const pathname = decodeURIComponent(parsedUrl.pathname);
    if (!pathname.startsWith("/src/")) return null;
    if (!/\.(js|jsx|mjs|cjs)$/.test(pathname)) return null;

    const localPath = path.resolve(REACT_APP_DIR, pathname.slice(1));
    if (!localPath.startsWith(`${SRC_DIR}${path.sep}`)) return null;
    if (!fs.existsSync(localPath)) return null;
    return localPath;
}

function collectSrcFiles(dir) {
    const files = [];
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const fullPath = path.join(dir, entry.name);
        if (entry.isDirectory()) {
            files.push(...collectSrcFiles(fullPath));
        } else if (/\.(js|jsx)$/.test(entry.name)) {
            files.push(fullPath);
        }
    }
    return files;
}

class UiCoverageReporter {
    onBegin() {
        if (!isUiCoverageEnabled()) return;
        fs.rmSync(RAW_COVERAGE_DIR, { recursive: true, force: true });
        fs.mkdirSync(RAW_COVERAGE_DIR, { recursive: true });
    }

    async onEnd() {
        if (!isUiCoverageEnabled() || !fs.existsSync(RAW_COVERAGE_DIR)) return;

        const rawFiles = fs
            .readdirSync(RAW_COVERAGE_DIR)
            .filter((name) => name.endsWith(".json"))
            .map((name) => path.join(RAW_COVERAGE_DIR, name));

        if (rawFiles.length === 0) {
            fs.rmSync(RAW_COVERAGE_DIR, { recursive: true, force: true });
            return;
        }

        const coverageMap = createCoverageMap({});
        const seenSrcFiles = new Set();

        for (const rawFile of rawFiles) {
            const entries = JSON.parse(fs.readFileSync(rawFile, "utf-8"));
            for (const entry of entries) {
                const localPath = resolveSourceFile(entry.url);
                if (!localPath) continue;
                seenSrcFiles.add(localPath);

                const converter = v8ToIstanbul(localPath, 0, { source: entry.source });
                await converter.load();
                converter.applyCoverage(entry.functions);
                coverageMap.merge(converter.toIstanbul());
            }
        }

        // Include unexecuted src JS/JSX files as 0% covered so totals reflect all UI source files.
        for (const srcFile of collectSrcFiles(SRC_DIR)) {
            if (seenSrcFiles.has(srcFile)) continue;
            const converter = v8ToIstanbul(srcFile);
            await converter.load();
            coverageMap.merge(converter.toIstanbul());
        }

        fs.rmSync(RAW_COVERAGE_DIR, { recursive: true, force: true });

        if (coverageMap.files().length === 0) return;

        const ReportContext = istanbulReport.createContext({
            dir: COVERAGE_DIR,
            defaultSummarizer: "nested",
            coverageMap,
        });

        console.log("\n=== Web UI JavaScript Coverage ===");
        reports.create("text").execute(ReportContext);
        reports.create("text-summary").execute(ReportContext);
        reports.create("html").execute(ReportContext);
        reports.create("json-summary").execute(ReportContext);
    }
}

module.exports = UiCoverageReporter;
module.exports.RAW_COVERAGE_DIR = RAW_COVERAGE_DIR;
module.exports.isUiCoverageEnabled = isUiCoverageEnabled;
