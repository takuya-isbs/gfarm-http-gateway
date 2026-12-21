const { test, expect } = require("./api-coverage-fixture");
const { openItemAction, scrollToItem } = require("./filelistview-helpers");

const {
    setupApiMocks,
    isVisible,
    checkItem,
    isMobileViewport,
    getListViewLocator,
    getRowLocator,
    findChildrenByPath,
    getSize,
    getTimeStr,
    getFileIconDefault,
    freezeTime,
    toNDJSON,
    FRONTEND_URL,
    ROUTE_STORAGE,
    TEST_CSRF_TOKEN,
    API_URL,
} = require("./test_func");

function getRowListSelector(page) {
    return isMobileViewport(page) ? '[data-testid^="row-list-sm-"]' : '[data-testid^="row-list-"]';
}

async function openEntry(page, locator) {
    if (isMobileViewport(page)) {
        await locator.locator(".file-item-name").click();
    } else {
        await locator.dblclick();
    }
}

async function selectSortOption(page, fieldLabel, directionLabel) {
    const mobile = isMobileViewport(page);
    if (!mobile) {
        const headerTestId = {
            Name: "header-name",
            Size: "header-size",
            Modified: "header-date",
        }[fieldLabel];
        await page.locator(`[data-testid="${headerTestId}"]`).click();
        return;
    }

    const listview = getListViewLocator(page);
    const sortDropdown = page.getByTestId("sort-menu-dropdown");
    if (fieldLabel) {
        await sortDropdown.click();
        await listview.locator(".dropdown-menu").getByText(fieldLabel, { exact: true }).click();
    }
    if (directionLabel) {
        await sortDropdown.click();
        await listview.locator(".dropdown-menu").getByText(directionLabel, { exact: true }).click();
    }
}

async function expectSortIndicator(page, fieldLabel, direction) {
    const iconTestId = `[data-testid="sort-icon-${direction}"]`;
    if (isMobileViewport(page)) {
        await expect(page.getByTestId("sort-menu-dropdown").locator(iconTestId)).toBeVisible();
        return;
    }
    const headerTestId = {
        Name: "header-name",
        Size: "header-size",
        Modified: "header-date",
    }[fieldLabel];
    await expect(page.locator(`[data-testid="${headerTestId}"]`).locator(iconTestId)).toBeVisible();
}

let mockState = null;

async function mockCustomDirList(page, buildItems) {
    await page.route("**/dir/*", async (route, request) => {
        if (request.method() !== "GET") {
            return await route.fallback();
        }
        const url = new URL(request.url());
        if (url.searchParams.get("effperm") === "on") {
            return await route.fallback();
        }
        const rawDirPath = url.pathname.replace(/^\/dir/, "") || "/";
        const requestedPath = decodeURIComponent(rawDirPath);
        const normalized = requestedPath === "/" ? "" : requestedPath.replace(/\/$/, "");
        const items = buildItems(normalized);
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body: toNDJSON(items),
        });
    });
}

// === Tests ===

test.beforeEach(async ({ context }) => {
    mockState = await setupApiMocks(context);
});

test.afterEach(() => {
    expect(mockState.unhandledRequests).toEqual([]);
});

// ID: WEB-LIST-001
test("Displays the file list when accessing an existing path", async ({ page }) => {
    const targetPath = "/";
    const expectedChildren = findChildrenByPath(mockState.fileStructure, targetPath);
    const mobile = isMobileViewport(page);
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);

    await expect(page.locator('[data-testid="storage-view"]')).toBeVisible();

    const checkboxHeader = page.locator(
        `[data-testid="${mobile ? "header-checkbox-sm" : "header-checkbox"}"]`
    );
    await expect(checkboxHeader).toBeVisible();
    await expect(checkboxHeader).not.toBeChecked();

    if (mobile) {
        await expect(page.locator('[data-testid="sort-menu-dropdown"]')).toBeVisible();
        await expect(page.locator('[data-testid="header-viewmode-sm"]')).toBeVisible();
    } else {
        await expect(page.locator('[data-testid="header-name"]')).toBeVisible();
        await expect(page.locator('[data-testid="header-size"]')).toBeVisible();
        await expect(page.locator('[data-testid="header-date"]')).toBeVisible();
    }

    const listview = getListViewLocator(page);
    await expect(listview.locator(getRowListSelector(page))).toHaveCount(expectedChildren.length);

    for (const expectedFile of expectedChildren) {
        const rowLocator = getRowLocator(page, expectedFile.name);
        await expect(rowLocator).toBeVisible();

        const ext = expectedFile.name.split(".").pop();
        const iconClassString = getFileIconDefault(ext, expectedFile.is_dir, expectedFile.is_sym);
        const iconCssSelector = "." + iconClassString.replace(/ /g, ".");
        await expect(rowLocator.locator(iconCssSelector)).toBeVisible();

        const fileCheckbox = rowLocator.locator('input[type="checkbox"][class="form-check-input"]');
        await expect(fileCheckbox).toBeVisible();
        await expect(fileCheckbox).not.toBeChecked();

        await expect(rowLocator).toContainText(expectedFile.name);
        await expect(rowLocator).toContainText(getSize(expectedFile.size, expectedFile.is_dir));
        await expect(rowLocator).toContainText(getTimeStr(expectedFile.mtime));
    }
});

// ID: WEB-LIST-002
test("Displays files in icon view", async ({ page }) => {
    const targetPath = "/";
    const expectedChildren = findChildrenByPath(mockState.fileStructure, targetPath);
    const mobile = isMobileViewport(page);
    if (!mobile) {
        await page.setViewportSize({ width: 1280, height: 800 });
    }
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);
    await expect(page.locator('[data-testid="storage-view"]')).toBeVisible();
    await page
        .locator(`[data-testid="${mobile ? "header-viewmode-sm" : "header-viewmode"}"]`)
        .click();

    const iconRows = page.locator('[data-testid^="row-icon-"]');
    await expect(iconRows.first()).toBeVisible();
    await expect(page.getByText(expectedChildren[0].name)).toBeVisible();
});

// ID: WEB-LIST-003
test("Shows an error message when accessing a nonexistent path", async ({ page }) => {
    const nonexistentPath = "/nonexistent-directory-12345";
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${nonexistentPath}`);

    await expect(page.getByRole("heading", { name: "Error!" })).toBeVisible();
    await expect(page.getByText("Error : 404")).toBeVisible();
    await expect(page.getByRole("link", { name: "Reload" })).toBeVisible();

    const homeLink = page.getByRole("link", { name: "Return to home" });
    await expect(homeLink).toBeVisible();
    await expect(homeLink).toHaveAttribute("href", `#${ROUTE_STORAGE}/documents`);
});

// ID: WEB-LIST-004
test("Displays a long file list correctly", async ({ page }) => {
    const numberOfFiles = 1000;

    await mockCustomDirList(page, (requestedPath) =>
        Array.from({ length: numberOfFiles }, (_, i) => ({
            mode_str: "-rw-r--r--",
            is_file: true,
            nlink: 1,
            uname: `user${i % 5}`,
            gname: "users",
            size: (i + 1) * 1024,
            mtime: 1748628000,
            name: `large_file_${i}.txt`,
            path: `${requestedPath}/large_file_${i}.txt`,
        }))
    );

    await page.goto(FRONTEND_URL);

    const mobile = isMobileViewport(page);
    const listview = getListViewLocator(page);
    await expect(listview).toBeVisible({ timeout: 30_000 });

    await listview.locator(`[data-testid="${mobile ? "row-list-sm-0" : "row-list-0"}"]`).click();
    const scroller = page.getByTestId(
        mobile ? "listview-scroll-mobile" : "listview-scroll-desktop"
    );
    const lastRow = listview.getByText(`large_file_${numberOfFiles - 1}.txt`, { exact: true });
    await expect(lastRow).not.toBeInViewport();

    await page.keyboard.press("End");

    await expect
        .poll(() =>
            scroller.evaluate(
                (element) => element.scrollHeight - element.clientHeight - element.scrollTop
            )
        )
        .toBeLessThanOrEqual(30);
    await expect(lastRow).toBeInViewport();
});

// ID: WEB-LIST-005
test("Scrolls to a deeply virtualized row", async ({ page }) => {
    test.setTimeout(35_000);

    const numberOfFiles = 300;
    const targetFileName = `file-${String(numberOfFiles - 1).padStart(4, "0")}.txt`;
    const viewport = page.viewportSize();
    await page.setViewportSize({
        width: isMobileViewport(page) ? viewport.width : 1280,
        height: 480,
    });

    await mockCustomDirList(page, (requestedPath) =>
        Array.from({ length: numberOfFiles }, (_, index) => {
            const name = `file-${String(index).padStart(4, "0")}.txt`;
            return {
                mode_str: "-rw-r--r--",
                is_file: true,
                nlink: 1,
                uname: "user",
                gname: "users",
                size: 1024,
                mtime: 1748628000,
                name,
                path: `${requestedPath}/${name}`,
            };
        })
    );

    await page.goto(FRONTEND_URL);
    const targetRow = await scrollToItem(page, targetFileName);
    await expect(targetRow).toBeVisible();
});

// ID: WEB-LIST-006
test("Renames an off-screen virtualized row and refresh the list", async ({ page }) => {
    test.setTimeout(25_000);

    const numberOfFiles = 40;
    const targetFileName = "zz-rename-source.txt";
    const renamedFileName = "renamed-by-webui.txt";
    const viewport = page.viewportSize();
    await page.setViewportSize({
        width: isMobileViewport(page) ? viewport.width : 1280,
        height: 480,
    });
    let fileList = [];

    await mockCustomDirList(page, (requestedPath) => {
        if (fileList.length === 0) {
            fileList = Array.from({ length: numberOfFiles }, (_, index) => ({
                mode_str: "-rw-r--r--",
                is_file: true,
                nlink: 1,
                uname: "user",
                gname: "users",
                size: 1024,
                mtime: 1748628000,
                name: `file-${String(index).padStart(3, "0")}.txt`,
                path: `${requestedPath}/file-${String(index).padStart(3, "0")}.txt`,
            }));
            fileList.push({
                mode_str: "-rw-r--r--",
                is_file: true,
                nlink: 1,
                uname: "user",
                gname: "users",
                size: 1024,
                mtime: 1748628000,
                name: targetFileName,
                path: `${requestedPath}/${targetFileName}`,
            });
        }
        return fileList;
    });
    await page.route("**/move", async (route) => {
        const { source, destination } = route.request().postDataJSON();
        const item = fileList.find((candidate) => candidate.path === source);
        item.name = destination.slice(destination.lastIndexOf("/") + 1);
        item.path = destination;
        await route.fulfill({ status: 200, contentType: "text/plain", body: "" });
    });

    await page.goto(FRONTEND_URL);
    await expect(getRowLocator(page, "file-000.txt")).toBeVisible();
    await expect(getRowLocator(page, targetFileName)).toHaveCount(0);

    await openItemAction(page, targetFileName, "rename");
    const renameModal = page.getByTestId("rename-modal");
    await renameModal.locator("#rename-input").fill(renamedFileName);

    const moveResponsePromise = page.waitForResponse(
        (response) =>
            response.request().method() === "POST" &&
            new URL(response.url()).pathname.endsWith("/move")
    );
    const directoryResponsePromise = page.waitForResponse(
        (response) =>
            response.request().method() === "GET" &&
            new URL(response.url()).pathname.includes("/dir/")
    );
    await renameModal.getByTestId("modal-button-confirm").click();
    expect((await moveResponsePromise).ok()).toBeTruthy();
    expect((await directoryResponsePromise).ok()).toBeTruthy();
    await expect(renameModal).not.toBeVisible();
    const renamedRow = await scrollToItem(page, renamedFileName);
    await expect(renamedRow).toBeVisible();
});

// ID: WEB-SORT-001
test("Sorts files by name (ascending and descending)", async ({ page }) => {
    const targetPath = "/";
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);

    const initialFiles = findChildrenByPath(mockState.fileStructure, targetPath);

    const fileNamesLocator = page.locator(getRowListSelector(page));

    const expectedAscendingNames = [...initialFiles].sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return a.name.toLowerCase().localeCompare(b.name.toLowerCase());
    });

    await expectSortIndicator(page, "Name", "asc");
    for (let i = 0; i < expectedAscendingNames.length; i++) {
        await expect(fileNamesLocator.nth(i)).toContainText(expectedAscendingNames[i].name);
    }

    const expectedDescendingNames = [...initialFiles].sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return b.name.toLowerCase().localeCompare(a.name.toLowerCase());
    });

    await selectSortOption(page, "Name", "Desc");
    await expectSortIndicator(page, "Name", "desc");
    for (let i = 0; i < expectedDescendingNames.length; i++) {
        await expect(fileNamesLocator.nth(i)).toContainText(expectedDescendingNames[i].name);
    }
});

// ID: WEB-SORT-002
test("Sorts files by size (ascending and descending)", async ({ page }) => {
    const targetPath = "/";
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);

    const initialFiles = findChildrenByPath(mockState.fileStructure, targetPath);

    const fileNamesLocator = page.locator(getRowListSelector(page));

    const expectedAscendingSizes = [...initialFiles].sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return a.size - b.size;
    });

    await selectSortOption(page, "Size", "Asc");
    await expectSortIndicator(page, "Size", "asc");
    for (let i = 0; i < expectedAscendingSizes.length; i++) {
        await expect(fileNamesLocator.nth(i)).toContainText(expectedAscendingSizes[i].name);
    }

    const expectedDescendingSizes = [...initialFiles].sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return b.size - a.size;
    });

    await selectSortOption(page, "Size", "Desc");
    await expectSortIndicator(page, "Size", "desc");
    for (let i = 0; i < expectedDescendingSizes.length; i++) {
        await expect(fileNamesLocator.nth(i)).toContainText(expectedDescendingSizes[i].name);
    }
});

// ID: WEB-SORT-003
test("Sorts files by updated date (ascending and descending)", async ({ page }) => {
    const targetPath = "/";
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);

    const initialFiles = findChildrenByPath(mockState.fileStructure, targetPath);

    const fileNamesLocator = page.locator(getRowListSelector(page));

    const expectedAscendingTimes = [...initialFiles].sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return a.mtime - b.mtime;
    });

    await selectSortOption(page, "Modified", "Asc");
    await expectSortIndicator(page, "Modified", "asc");
    for (let i = 0; i < expectedAscendingTimes.length; i++) {
        await expect(fileNamesLocator.nth(i)).toContainText(expectedAscendingTimes[i].name);
    }

    const expectedDescendingTimes = [...initialFiles].sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return b.mtime - a.mtime;
    });

    await selectSortOption(page, "Modified", "Desc");
    await expectSortIndicator(page, "Modified", "desc");
    for (let i = 0; i < expectedDescendingTimes.length; i++) {
        await expect(fileNamesLocator.nth(i)).toContainText(expectedDescendingTimes[i].name);
    }
});

// ID: WEB-SORT-004
test("Filters files by extension (.txt)", async ({ page }) => {
    const targetPath = "/documents";
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);

    const initialFiles = findChildrenByPath(mockState.fileStructure, targetPath);
    const expectedTxtFiles = initialFiles.filter(
        (file) => file.is_file && file.name.endsWith(".txt")
    );
    const unexpectedDocxFile = initialFiles.find(
        (file) => file.is_file && file.name.endsWith(".docx")
    );
    const folder = initialFiles.find((file) => !file.is_file);

    const filterToggleButton = page.locator('[data-testid="file-filter-dropdown"]');
    await expect(filterToggleButton).toBeVisible();
    await filterToggleButton.click();

    const clearButton = page.locator('[data-testid="file-filter-clear-button"]');
    await expect(clearButton).toBeVisible();

    const txtFilterCheckbox = page.locator('input[id="HomePage-dropdown-filter-.txt"]');
    await expect(txtFilterCheckbox).toBeVisible();
    await txtFilterCheckbox.check();

    await filterToggleButton.click();

    const listview = getListViewLocator(page);
    const rowListSelector = getRowListSelector(page);
    await expect(listview.locator(rowListSelector)).toHaveCount(expectedTxtFiles.length);

    for (const expectedFile of expectedTxtFiles) {
        await isVisible(page, expectedFile.name);
    }
    if (unexpectedDocxFile) {
        await isVisible(page, unexpectedDocxFile.name, true);
    }
    if (folder) {
        await isVisible(page, folder.name, true);
    }

    await expect(filterToggleButton).toHaveText(".txt");

    await filterToggleButton.click();
    await clearButton.click();

    await expect(listview.locator(rowListSelector)).toHaveCount(initialFiles.length);
    for (const expectedFile of initialFiles) {
        await isVisible(page, expectedFile.name);
    }
});

// ID: WEB-SORT-005
test("Filters folders alone and together with a file extension", async ({ page }) => {
    const targetPath = "/documents";
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);

    const initialFiles = findChildrenByPath(mockState.fileStructure, targetPath);
    const folders = initialFiles.filter((file) => !file.is_file);
    const txtFiles = initialFiles.filter((file) => file.is_file && file.name.endsWith(".txt"));
    const filterToggleButton = page.locator('[data-testid="file-filter-dropdown"]');
    const listview = getListViewLocator(page);
    const rowListSelector = getRowListSelector(page);

    await filterToggleButton.click();
    const folderFilter = page.locator("#HomePage-dropdown-filter-Folder");
    await expect(folderFilter).toBeVisible();
    await expect(page.locator('label[for="HomePage-dropdown-filter-Folder"]')).toHaveText("Folder");
    await folderFilter.check();
    await filterToggleButton.click();

    await expect(listview.locator(rowListSelector)).toHaveCount(folders.length);
    for (const folder of folders) {
        await isVisible(page, folder.name);
    }
    for (const txtFile of txtFiles) {
        await isVisible(page, txtFile.name, true);
    }

    await filterToggleButton.click();
    await page.locator('input[id="HomePage-dropdown-filter-.txt"]').check();
    await filterToggleButton.click();

    await expect(listview.locator(rowListSelector)).toHaveCount(folders.length + txtFiles.length);
    for (const folder of folders) {
        await isVisible(page, folder.name);
    }
    for (const txtFile of txtFiles) {
        await isVisible(page, txtFile.name);
    }
});

// ID: WEB-SORT-006
test("Leaves a visible gap between file type checkboxes and labels", async ({ page }) => {
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);

    await page.locator('[data-testid="file-filter-dropdown"]').click();

    for (const type of ["Folder", ".txt"]) {
        const label = page.locator(`label[for="HomePage-dropdown-filter-${type}"]`);
        await expect(label).toBeVisible();
        await expect(label).toHaveCSS("column-gap", "8px");
    }
});

test.describe("Modified date filtering with fixed UTC timezone", () => {
    test.use({ timezoneId: "UTC" });

    const datedItems = [
        { name: "today_file.txt", iso: "2025-06-15T10:00:00Z" },
        { name: "week_file.txt", iso: "2025-06-11T10:00:00Z" },
        { name: "month_file.txt", iso: "2025-06-02T10:00:00Z" },
        { name: "thirty_days_file.txt", iso: "2025-05-25T10:00:00Z" },
        { name: "year_file.txt", iso: "2025-02-10T10:00:00Z" },
        { name: "last_year_within_365.txt", iso: "2024-09-01T10:00:00Z" },
        { name: "old_file.txt", iso: "2023-01-01T10:00:00Z" },
    ];

    const expectedByFilter = {
        today: ["today_file.txt"],
        week: ["today_file.txt", "week_file.txt"],
        month: ["today_file.txt", "week_file.txt", "month_file.txt", "thirty_days_file.txt"],
        year: [
            "today_file.txt",
            "week_file.txt",
            "month_file.txt",
            "thirty_days_file.txt",
            "year_file.txt",
            "last_year_within_365.txt",
        ],
        this_month: ["today_file.txt", "week_file.txt", "month_file.txt"],
        this_year: [
            "today_file.txt",
            "week_file.txt",
            "month_file.txt",
            "thirty_days_file.txt",
            "year_file.txt",
        ],
    };

    // ID: WEB-SORT-007
    test("Filters files by modified date using all available options", async ({ page }) => {
        await freezeTime(page, "2025-06-15T12:00:00Z");
        await mockCustomDirList(page, (requestedPath) =>
            datedItems.map((item) => ({
                mode_str: "-rw-r--r--",
                is_file: true,
                is_dir: false,
                is_sym: false,
                nlink: 1,
                uname: "user1",
                gname: "users",
                size: 1024,
                mtime: Math.floor(Date.parse(item.iso) / 1000),
                name: item.name,
                path: `${requestedPath}/${item.name}`,
            }))
        );

        await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);

        const dateFilterToggleButton = page.locator('[data-testid="date-filter-dropdown"]');
        await expect(dateFilterToggleButton).toBeVisible();

        const filtersToTest = [
            { label: "Today", value: "today" },
            { label: "Last 7 Days", value: "week" },
            { label: "Last 30 days", value: "month" },
            { label: "Last 1 year", value: "year" },
            { label: "This Month", value: "this_month" },
            { label: "This Year", value: "this_year" },
        ];

        const listview = getListViewLocator(page);
        const rowListSelector = getRowListSelector(page);

        for (const { label, value } of filtersToTest) {
            await dateFilterToggleButton.click();
            const option = page.locator(`#dropdown-filter-${value}`);
            await expect(option).toBeVisible();
            await option.click();

            await expect(dateFilterToggleButton).toHaveText(label);

            const expectedNames = expectedByFilter[value];
            await expect(listview.locator(rowListSelector)).toHaveCount(expectedNames.length);

            for (const name of expectedNames) {
                await isVisible(page, name);
            }
            for (const item of datedItems) {
                if (!expectedNames.includes(item.name)) {
                    await isVisible(page, item.name, true);
                }
            }
        }

        await dateFilterToggleButton.click();
        await page.locator('[data-testid="date-filter-clear-button"]').click();

        await expect(dateFilterToggleButton).toHaveText("Filter by Modified");
        await expect(listview.locator(rowListSelector)).toHaveCount(datedItems.length);
    });
});

// ID: WEB-NAV-001
test("Displays the current directory path in breadcrumb navigation", async ({ page }) => {
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);

    const rootbutton = page.locator("ol.breadcrumb button.btn.p-0").first();
    await expect(rootbutton).toBeVisible();
    await expect(rootbutton.getByAltText("Logo")).toBeVisible();

    await expect(page.locator("ol.breadcrumb li")).toHaveCount(1);
    await expect(
        page.locator("ol.breadcrumb li").filter({ hasText: "documents" })
    ).not.toBeVisible();

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents/presentations`);
    await expect(rootbutton).toBeVisible();

    const documentsBreadcrumb = page.locator("ol.breadcrumb li button", { hasText: "documents" });
    await expect(documentsBreadcrumb).toBeVisible();
    await expect(
        page.locator("ol.breadcrumb li button", { hasText: "presentations" })
    ).toBeVisible();
    await expect(page.locator("ol.breadcrumb li")).toHaveCount(3);

    await documentsBreadcrumb.click();
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    await expect(page.locator("ol.breadcrumb li")).toHaveCount(2);

    await rootbutton.click();
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);
    await expect(page.locator("ol.breadcrumb li")).toHaveCount(1);

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents/presentations/`);
    await expect(
        page.locator("ol.breadcrumb li button", { hasText: "presentations" })
    ).toBeVisible();
    await expect(page.locator("ol.breadcrumb li")).toHaveCount(3);

    const homebutton = page.locator('[data-testid="home-button"]');
    await expect(homebutton).toBeVisible();
    await homebutton.click();
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    await isVisible(page, "report.docx");
});

// ID: WEB-NAV-002
test("Opens a file in a new tab when double-clicked", async ({ page, context }) => {
    const currentDirectory = "/documents";
    const testFileName = "report.docx";
    const testFilePath = `${currentDirectory}/${testFileName}`;

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const fileRow = getRowLocator(page, testFileName);
    await expect(fileRow).toBeVisible();

    const newPagePromise = context.waitForEvent("page");
    await openEntry(page, fileRow);
    const newPage = await newPagePromise;

    await newPage.waitForLoadState("load");
    await expect(newPage).toHaveURL(`${FRONTEND_URL.replace("3000", "8080")}/file${testFilePath}`);
    await expect(newPage.locator("body")).toContainText(`This is the content of ${testFilePath}.`);

    await newPage.close();
});

// ID: WEB-NAV-003
test("Navigates into a directory when double-clicked", async ({ page }) => {
    const currentDirectory = "/documents";
    const testDirectoryName = "presentations";
    const expectedNewPath = `${currentDirectory}/${testDirectoryName}`;
    const expectedFileName = "q1_review.pptx";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const directoryRow = getRowLocator(page, testDirectoryName);
    await expect(directoryRow).toBeVisible();
    await openEntry(page, directoryRow);

    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}${expectedNewPath}`);

    const expectedChildrenInNewDir = findChildrenByPath(mockState.fileStructure, expectedNewPath);
    const listview = getListViewLocator(page);
    await expect(listview.locator(getRowListSelector(page))).toHaveCount(
        expectedChildrenInNewDir.length
    );
    await isVisible(page, expectedFileName);
    await expect(
        page.locator("ol.breadcrumb li button", { hasText: testDirectoryName })
    ).toBeVisible();
});

// ID: WEB-NAV-004
test("Opens target file when double-clicking a file symbolic link", async ({ page, context }) => {
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/symlinks`);

    const fileLinkRow = getRowLocator(page, "link_to_file");
    await expect(fileLinkRow).toBeVisible();
    const newPagePromise = context.waitForEvent("page");
    await openEntry(page, fileLinkRow);
    const newPage = await newPagePromise;
    await newPage.waitForLoadState("load");
    await expect(newPage).toHaveURL("http://localhost:8080/file/documents/report.docx");
    await expect(newPage.locator("body")).toContainText(
        "This is the content of /documents/report.docx."
    );
    await newPage.close();
});

// ID: WEB-NAV-005
test("Navigates to target directory when double-clicking a directory symbolic link", async ({
    page,
}) => {
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/symlinks`);

    const dirLinkRow = getRowLocator(page, "link_to_dir");
    await expect(dirLinkRow).toBeVisible();
    await openEntry(page, dirLinkRow);
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    await isVisible(page, "report.docx");
});

// ID: WEB-NAV-006
test("Shows 404 notification when double-clicking a broken symbolic link", async ({ page }) => {
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/symlinks`);

    await openEntry(page, getRowLocator(page, "broken_link"));
    const errorNotification = page.locator('[data-testid^="notification-"]');
    await expect(errorNotification).toBeVisible();
    await expect(errorNotification).toContainText("404");
});

// ID: WEB-NAV-007
test("Navigates back and forward between directories and render list contents", async ({
    page,
}) => {
    const firstPath = "/documents";
    const secondPath = "/documents/presentations";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${firstPath}`);
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}${firstPath}`);
    await isVisible(page, "report.docx");

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${secondPath}`);
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}${secondPath}`);
    await isVisible(page, "q1_review.pptx");

    await page.goBack();
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}${firstPath}`);
    await isVisible(page, "report.docx");

    await page.goForward();
    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}${secondPath}`);
    await isVisible(page, "q1_review.pptx");
});

// ID: WEB-LIST-007
test("Selects all items via header checkbox and keyboard shortcuts", async ({ page }) => {
    const targetPath = "/documents";
    const expectedChildren = findChildrenByPath(mockState.fileStructure, targetPath);

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);
    await isVisible(page, "report.docx");

    const headerCheckbox = page.getByTestId(
        isMobileViewport(page) ? "header-checkbox-sm" : "header-checkbox"
    );
    await headerCheckbox.check();
    await expect(page.getByTestId("action-menu")).toContainText(
        `${expectedChildren.length} selected`
    );

    await headerCheckbox.uncheck();
    await expect(page.getByTestId("action-menu")).not.toBeVisible();

    await page.keyboard.press("Control+a");
    await expect(page.getByTestId("action-menu")).toContainText(
        `${expectedChildren.length} selected`
    );

    await page.keyboard.press("Escape");
    await expect(page.getByTestId("action-menu")).not.toBeVisible();

    if (isMobileViewport(page)) {
        // Touch rows open items on row click, so select via checkbox and move focus off the input.
        await checkItem(page, "report.docx");
        await page.evaluate(() => document.activeElement?.blur());
    } else {
        await getRowLocator(page, "report.docx").click();
    }
    await page.keyboard.press("F2");
    await expect(page.getByTestId("rename-modal")).toBeVisible();
    await page.getByTestId("rename-modal").getByTestId("modal-button-cancel").click();

    await page.keyboard.press("Delete");
    await expect(page.getByTestId("delete-modal")).toBeVisible();
    await page.getByTestId("delete-modal").getByTestId("modal-button-cancel").click();
});

// ID: WEB-NAV-008
test("Automatically redirects to the home directory when accessing the root URL", async ({
    page,
}) => {
    const targetPath = "/documents";

    await page.goto(`${FRONTEND_URL}/`);

    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}${targetPath}`);
    await expect(page.locator("ol.breadcrumb li button", { hasText: "documents" })).toBeVisible();
});

// ID: WEB-NAV-009
test("Navigates into the sole directory when a directory has only one subdirectory", async ({
    page,
}) => {
    const parentPath = "/solo";
    const childName = "only_dir";
    const childPath = `${parentPath}/${childName}`;
    const innerFileName = "inside.txt";

    await page.route("**/dir/**", async (route, request) => {
        if (request.method() !== "GET") {
            return await route.fallback();
        }
        const url = new URL(request.url());
        if (url.searchParams.get("effperm") === "on") {
            return await route.fallback();
        }
        const requestedPath = decodeURIComponent(url.pathname.replace(/^\/dir/, "") || "/");
        const normalized = requestedPath === "/" ? "" : requestedPath.replace(/\/$/, "");
        if (normalized === parentPath) {
            return await route.fulfill({
                status: 200,
                contentType: "application/x-ndjson",
                body: toNDJSON([
                    {
                        name: childName,
                        path: childPath,
                        is_file: false,
                        is_dir: true,
                        is_sym: false,
                        size: 0,
                        mtime: 1700000000,
                    },
                ]),
            });
        }
        if (normalized === childPath) {
            return await route.fulfill({
                status: 200,
                contentType: "application/x-ndjson",
                body: toNDJSON([
                    {
                        name: innerFileName,
                        path: `${childPath}/${innerFileName}`,
                        is_file: true,
                        is_dir: false,
                        is_sym: false,
                        size: 12,
                        mtime: 1700000000,
                    },
                ]),
            });
        }
        return await route.fallback();
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${parentPath}`);
    await isVisible(page, childName);

    const row = getRowLocator(page, childName);
    await row.locator(".file-item-name").click();

    await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}${childPath}`);
    await isVisible(page, innerFileName);
    await expect(page.locator(".custom-sidepanel")).toHaveClass(/hide/);
});

// ID: WEB-LIST-008
test("Displays unsupported name badge and disables controls for filenames with newline", async ({
    page,
}) => {
    const rawName = "bad\nfile.txt";
    const sanitizedName = "badfile.txt";

    await page.route(`${API_URL}/dir/documents*`, async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body:
                JSON.stringify({
                    name: "normal.txt",
                    path: "/documents/normal.txt",
                    type: "file",
                    size: 5,
                    mode: "0644",
                    user: "user1",
                    group: "group1",
                    mtime: 1717232400,
                }) +
                "\n" +
                JSON.stringify({
                    name: rawName,
                    path: `/documents/${rawName}`,
                    type: "file",
                    size: 10,
                    mode: "0644",
                    user: "user1",
                    group: "group1",
                    mtime: 1717232400,
                }) +
                "\n",
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    const row = page.locator(".file-list").filter({
        hasText: sanitizedName,
    });
    await expect(row).toBeVisible();
    await expect(row).toHaveClass(/text-muted/);
    await expect(row).toContainText(sanitizedName);
    await expect(row.getByTestId("unsupported-name-badge")).toBeVisible();
    await expect(row.locator('input[type="checkbox"]')).toBeDisabled();
    await expect(row.locator("button")).toHaveCount(0);

    // Select-all excludes unsupported-name entries.
    if (!isMobileViewport(page)) {
        await page.getByTestId("header-checkbox").click();
        await expect(
            page
                .locator(".file-list")
                .filter({ hasText: "normal.txt" })
                .locator('input[type="checkbox"]')
        ).toBeChecked();
        await expect(row.locator('input[type="checkbox"]')).not.toBeChecked();

        // Switch to IconView and verify unsupported-name restrictions hold there too.
        await page.getByTestId("header-viewmode").click();
        const card = page.locator(".file-item").filter({ hasText: sanitizedName });
        await expect(card).toBeVisible();
        await expect(card).toHaveClass(/text-muted/);
        await expect(card.getByTestId("unsupported-name-badge")).toBeVisible();
        await expect(card.locator('input[type="checkbox"]')).toBeDisabled();
        await expect(card.locator("button")).toHaveCount(0);
    }
});

// ID: WEB-LIST-009
test("Displays unsupported name badge and disables controls on mobile for filenames with newline", async ({
    page,
}) => {
    await page.setViewportSize({ width: 375, height: 667 });
    const rawName = "bad\ndir";
    const sanitizedName = "baddir";

    await page.route(`${API_URL}/dir/documents*`, async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body:
                JSON.stringify({
                    name: rawName,
                    path: `/documents/${rawName}`,
                    type: "dir",
                    is_dir: true,
                    size: 0,
                    mode: "0755",
                    user: "user1",
                    group: "group1",
                    mtime: 1717232400,
                }) + "\n",
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    const row = page.locator(".file-list").filter({
        hasText: sanitizedName,
    });
    await expect(row).toBeVisible();
    await expect(row).toHaveClass(/text-muted/);
    await expect(row).toContainText(sanitizedName);
    await expect(row.getByTestId("unsupported-name-badge")).toBeVisible();
    await expect(row.locator('input[type="checkbox"]')).toBeDisabled();
    await expect(row.locator("button")).toHaveCount(0);
});

// ID: WEB-NAV-010
test("Wraps breadcrumb items onto multiple lines when path has many segments", async ({ page }) => {
    await page.setViewportSize({ width: 480, height: 800 });
    const deepPath = "/dir1/dir2/dir3/dir4/dir5/dir6/dir7/dir8/dir9/dir10/dir11/dir12";

    await page.route(`${API_URL}/dir${deepPath}*`, async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body: "",
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${deepPath}`);
    const items = page.locator('nav[aria-label="breadcrumb"] li.breadcrumb-item');
    await expect(items).toHaveCount(13);

    const firstBox = await items.nth(1).boundingBox();
    const lastBox = await items.nth(12).boundingBox();
    expect(firstBox).not.toBeNull();
    expect(lastBox).not.toBeNull();
    expect(lastBox.y).toBeGreaterThan(firstBox.y);

    const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth
    );
    expect(overflow).toBe(false);
});

// ID: WEB-NAV-011
test("Wraps a long folder name inside the breadcrumb and list without horizontal overflow", async ({
    page,
}) => {
    await page.setViewportSize({ width: 375, height: 667 });
    const longSegment = "very_long_folder_name_without_spaces_".repeat(4);
    const longPath = `/${longSegment}`;

    await page.route(`${API_URL}/dir${longPath}*`, async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body:
                JSON.stringify({
                    name: `${longSegment}_child`,
                    path: `${longPath}/${longSegment}_child`,
                    type: "dir",
                    is_dir: true,
                    size: 0,
                    mode: "0755",
                    user: "user1",
                    group: "group1",
                    mtime: 1717232400,
                }) + "\n",
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${longPath}`);
    const btn = page.locator('nav[aria-label="breadcrumb"] li.breadcrumb-item button').nth(1);
    await expect(btn).toBeVisible();

    const box = await btn.boundingBox();
    expect(box).not.toBeNull();
    expect(box.width).toBeLessThanOrEqual(375);

    const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth
    );
    expect(overflow).toBe(false);
});

// ID: WEB-SORT-008
test("Filters by Symlink, No extension, and dotfile .folder without colliding with Folder", async ({
    page,
}) => {
    const entries = [
        { name: "subdir", is_file: false, is_dir: true, is_sym: false, size: 0, mtime: 1700000000 },
        {
            name: "link_to_file",
            is_file: false,
            is_dir: false,
            is_sym: true,
            size: 10,
            mtime: 1700000000,
        },
        {
            name: "README",
            is_file: true,
            is_dir: false,
            is_sym: false,
            size: 20,
            mtime: 1700000000,
        },
        {
            name: "config.folder",
            is_file: true,
            is_dir: false,
            is_sym: false,
            size: 30,
            mtime: 1700000000,
        },
    ];

    await page.route("**/dir/filter_types_dir**", async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body: toNDJSON(
                entries.map((e) => ({
                    path: `/filter_types_dir/${e.name}`,
                    ...e,
                    mode: e.is_dir ? "0755" : "0644",
                    uname: "user1",
                    gname: "group1",
                }))
            ),
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/filter_types_dir`);
    const filterToggleButton = page.locator('[data-testid="file-filter-dropdown"]');
    await filterToggleButton.click();

    await expect(page.locator('label[for="HomePage-dropdown-filter-Folder"]')).toHaveText("Folder");
    await expect(page.locator('label[for="HomePage-dropdown-filter-Symlink"]')).toHaveText(
        "Symlink"
    );
    await expect(page.locator('label[for="HomePage-dropdown-filter-No extension"]')).toHaveText(
        "No extension"
    );
    await expect(page.locator('label[for="HomePage-dropdown-filter-.folder"]')).toHaveText(
        ".folder"
    );

    await page.locator('input[id="HomePage-dropdown-filter-Symlink"]').check();
    await filterToggleButton.click();
    await isVisible(page, "link_to_file");
    await isVisible(page, "subdir", true);
    await isVisible(page, "README", true);
    await isVisible(page, "config.folder", true);
});

// ID: WEB-NAV-012
test("Caps breadcrumb height with vertical scroll so file list remains visible", async ({
    page,
}) => {
    await page.setViewportSize({ width: 375, height: 667 });
    const deepPath =
        "/" +
        Array.from({ length: 20 }, (_, i) => `very_long_directory_segment_${i + 1}`).join("/");

    await page.route(`**/dir${deepPath}**`, async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body: toNDJSON([
                {
                    path: `${deepPath}/visible_file.txt`,
                    name: "visible_file.txt",
                    is_file: true,
                    is_dir: false,
                    is_sym: false,
                    size: 10,
                    mtime: 1700000000,
                    mode: "0644",
                    uname: "user1",
                    gname: "group1",
                },
            ]),
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${deepPath}`);

    const breadcrumbNav = page.locator('nav[aria-label="breadcrumb"]');
    await expect(breadcrumbNav).toBeVisible();
    const metrics = await breadcrumbNav.evaluate((el) => ({
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
        scrollTop: el.scrollTop,
        overflowY: getComputedStyle(el).overflowY,
    }));
    expect(metrics.overflowY).toBe("scroll");
    expect(metrics.scrollHeight).toBeGreaterThan(metrics.clientHeight);
    expect(metrics.scrollTop).toBeGreaterThan(0);
    await expect(breadcrumbNav.locator("li.breadcrumb-item button").last()).toHaveText(
        "very_long_directory_segment_20/"
    );

    await isVisible(page, "visible_file.txt");
});

// ID: WEB-LIST-010
test("Scrolls file list to the last item on short viewports", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 380 });
    const entries = Array.from({ length: 10 }, (_, i) => {
        const num = String(i + 1).padStart(2, "0");
        return {
            path: `/short_vp_dir/file_${num}.txt`,
            name: `file_${num}.txt`,
            is_file: true,
            is_dir: false,
            is_sym: false,
            size: 10,
            mtime: 1700000000,
            mode: "0644",
            uname: "user1",
            gname: "group1",
        };
    });

    await page.route("**/dir/short_vp_dir**", async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body: toNDJSON(entries),
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/short_vp_dir`);
    await isVisible(page, "file_01.txt");

    const listview = getListViewLocator(page);
    await expect(listview).toBeVisible();
    const scrollContainer = listview.locator(".always-show-scrollbar");
    await expect(scrollContainer).toBeVisible();
    const listOverflowY = await scrollContainer.evaluate((el) => getComputedStyle(el).overflowY);
    expect(listOverflowY).toBe("scroll");
    await expect
        .poll(async () => {
            await scrollContainer.evaluate((el) => {
                el.scrollTop = el.scrollHeight;
            });
            const row = listview.locator('[data-testid="row-sm-file_10.txt"]').first();
            return (await row.count()) > 0 && (await row.isVisible());
        })
        .toBe(true);
    await isVisible(page, "file_10.txt");
});

// ID: WEB-NAV-013
test("Navigates to parent directory with parent-dir-button and disables it at root", async ({
    page,
}) => {
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents/presentations`);

    const parentBtn = page.locator('[data-testid="parent-dir-button"]');
    await expect(parentBtn).toBeVisible();
    await expect(parentBtn).toBeEnabled();

    await parentBtn.click();
    await expect(page).toHaveURL(new RegExp(`#${ROUTE_STORAGE}/documents$`));

    await parentBtn.click();
    await expect(page).toHaveURL(new RegExp(`#${ROUTE_STORAGE}/$`));
    await expect(parentBtn).toBeDisabled();
});

// ID: WEB-LIST-011
test("Does not duplicate file rows when overlapping directory fetches occur", async ({ page }) => {
    const entry = {
        name: "from-client.txt",
        path: "/dup_race_dir/from-client.txt",
        is_file: true,
        is_dir: false,
        is_sym: false,
        size: 12,
        mtime: 1700000000,
        mode: "0644",
        uname: "user1",
        gname: "group1",
    };
    let fetchCount = 0;

    await page.route("**/dir/dup_race_dir**", async (route) => {
        fetchCount += 1;
        if (fetchCount === 1) {
            await new Promise((resolve) => setTimeout(resolve, 150));
        }
        await route.fulfill({
            status: 200,
            contentType: "application/x-ndjson",
            body: `${JSON.stringify(entry)}\n`,
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/dup_race_dir`);
    await expect.poll(() => fetchCount).toBeGreaterThanOrEqual(1);
    await page.locator("ol.breadcrumb li button", { hasText: "dup_race_dir" }).click();
    await expect.poll(() => fetchCount).toBeGreaterThanOrEqual(2);
    await expect(getRowLocator(page, "from-client.txt")).toHaveCount(1);
    await expect(getRowLocator(page, "from-client.txt")).toBeVisible();
});

// ID: WEB-NAV-014
test("Navigates to root and warns on home-button click when home_directory is not set", async ({
    page,
}) => {
    await page.route("**/user_info", async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
                username: "user1",
                home_directory: "",
            }),
        });
    });

    // Initial visit falls back to root without showing a warning notification
    await page.goto(`${FRONTEND_URL}/`);
    await expect(page).toHaveURL(new RegExp(`#${ROUTE_STORAGE}/?$`));
    await expect(page.locator('[data-testid^="notification-"]')).toHaveCount(0);

    // Navigate into a subdirectory, then click home-button -> navigates to / and warns
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    await isVisible(page, "report.docx");
    await page.getByTestId("home-button").click();

    await expect(page).toHaveURL(new RegExp(`#${ROUTE_STORAGE}/?$`));
    const notification = page.locator('[data-testid^="notification-"]');
    await expect(notification).toBeVisible();
    await expect(notification).toContainText(/home directory/i);
});

// ID: WEB-NAV-015
test("Falls back to root with warning on initial visit and home-button click when home_directory does not exist", async ({
    page,
}) => {
    await page.route("**/user_info", async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
                username: "user1",
                home_directory: "/missing_home",
            }),
        });
    });
    await page.route("**/dir/missing_home**", async (route) => {
        await route.fulfill({
            status: 404,
            contentType: "application/json",
            body: JSON.stringify({ detail: "No such file or directory" }),
        });
    });

    // Initial visit falls back to root with warning notification (no 404 ErrorPage)
    await page.goto(`${FRONTEND_URL}/`);
    await expect(page).toHaveURL(new RegExp(`#${ROUTE_STORAGE}/?$`));
    const notification = page.locator('[data-testid^="notification-"]');
    await expect(notification.first()).toBeVisible();
    await expect(notification.first()).toContainText(/home directory/i);

    // Click home-button -> also falls back to / with warning notification (no 404 ErrorPage)
    await page.getByTestId("home-button").click();
    await expect(page).toHaveURL(new RegExp(`#${ROUTE_STORAGE}/?$`));
    await expect(page.getByTestId("error-return-root")).toHaveCount(0);
});

// ID: WEB-NAV-016
test("Displays warning, error, and badge contrast classes as expected in dark mode", async ({
    page,
}) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.route("**/user_info", async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
                username: "user1",
                home_directory: "",
            }),
        });
    });

    // Warning notification: text-bg-warning + standard btn-close (no btn-close-white)
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    await isVisible(page, "report.docx");
    await page.getByTestId("home-button").click();

    const warningToast = page.locator('[data-testid^="notification-"]').first();
    await expect(warningToast).toBeVisible();
    await expect(warningToast).toHaveClass(/text-bg-warning/);
    const warningColors = await warningToast.evaluate((el) => {
        const style = getComputedStyle(el);
        return { color: style.color, bg: style.backgroundColor };
    });
    expect(warningColors.color).not.toBe(warningColors.bg);
    const warningClose = warningToast.locator(".btn-close");
    await expect(warningClose).toBeVisible();
    await expect(warningClose).not.toHaveClass(/btn-close-white/);
    await warningClose.click();

    // Error notification: text-bg-danger + btn-close-white
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/symlinks`);
    await openEntry(page, getRowLocator(page, "broken_link"));
    const errorToast = page.locator('[data-testid^="notification-"]').first();
    await expect(errorToast).toBeVisible();
    await expect(errorToast).toHaveClass(/text-bg-danger/);
    await expect(errorToast.locator(".btn-close")).toHaveClass(/btn-close-white/);
});

// ID: WEB-FLV-012
test("Offers only single-file downloads and hides gfptar in stateless mode", async ({ page }) => {
    await page.route("**/user_info", async (route) => {
        await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
                username: "testuser",
                loginname: "testuser",
                home_directory: "/",
                csrf_token: TEST_CSRF_TOKEN,
                stateless_mode: true,
            }),
        });
    });

    const items = [
        { name: "documents", path: "/documents", is_dir: true },
        { name: "link", path: "/link", is_sym: true },
        { name: "file.txt", path: "/file.txt", is_file: true },
    ].map((item) => ({
        is_dir: false,
        is_file: false,
        is_sym: false,
        size: 0,
        mtime: 1700000000,
        ...item,
    }));
    await mockCustomDirList(page, () => items);

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);
    const directory = getRowLocator(page, "documents");
    const directoryCheckbox = directory.getByRole("checkbox");
    const linkCheckbox = getRowLocator(page, "link").getByRole("checkbox");
    const fileCheckbox = getRowLocator(page, "file.txt").getByRole("checkbox");
    await directoryCheckbox.check();

    await expect(page.getByTestId("action-menu")).toBeVisible();
    await expect(page.getByTestId("action-menu-gfptar")).toHaveCount(0);
    const download = page.getByTestId("action-menu-download");
    await expect(download).toHaveCount(0);
    await directory.getByTestId("item-menu").click();
    const menu = page.getByRole("menu");
    await expect(menu).toBeVisible();
    await expect(menu.getByRole("button", { name: "Download", exact: true })).toHaveCount(0);
    await directory.getByTestId("item-menu").click();

    await directoryCheckbox.uncheck();
    await linkCheckbox.check();
    await expect(download).toHaveCount(0);
    await linkCheckbox.uncheck();
    await fileCheckbox.check();
    await expect(download).not.toHaveCount(0);
    await linkCheckbox.check();
    await expect(download).toHaveCount(0);
});

// ID: WEB-NAV-016
test("Reloads the current directory using the reload button between home and parent buttons", async ({
    page,
}) => {
    const currentDirectory = "/documents";
    let dirFetchCount = 0;

    await page.route(`**/dir${currentDirectory}**`, async (route) => {
        dirFetchCount += 1;
        await route.fallback();
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);
    const homeButton = page.getByTestId("home-button");
    const reloadButton = page.getByTestId("reload-button");
    const parentButton = page.getByTestId("parent-dir-button");

    await expect(homeButton).toBeVisible();
    await expect(reloadButton).toBeVisible();
    await expect(parentButton).toBeVisible();

    const order = await page.evaluate(() => {
        const ids = ["home-button", "reload-button", "parent-dir-button"];
        const parent = document.querySelector('[data-testid="home-button"]').parentElement;
        const children = Array.from(parent.querySelectorAll("[data-testid]")).map((el) =>
            el.getAttribute("data-testid")
        );
        return ids.map((id) => children.indexOf(id));
    });
    expect(order[0]).toBeGreaterThanOrEqual(0);
    expect(order[0]).toBeLessThan(order[1]);
    expect(order[1]).toBeLessThan(order[2]);

    const countBeforeReload = dirFetchCount;
    await reloadButton.click();
    await expect.poll(() => dirFetchCount).toBeGreaterThan(countBeforeReload);
});

// ID: WEB-NAV-017
test("Opens directory by name single-click and keeps row-area behavior per viewport", async ({
    page,
}) => {
    if (isMobileViewport(page)) {
        // Ensure hasTouchScreen() returns true like real touch devices and DevTools emulation.
        await page.addInitScript(() => {
            Object.defineProperty(navigator, "maxTouchPoints", { get: () => 5 });
        });
    }
    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);
    const dirRow = getRowLocator(page, "documents");
    await expect(dirRow).toBeVisible();

    if (isMobileViewport(page)) {
        // Tapping row metadata neither navigates nor selects the row on mobile.
        await dirRow.locator(".small-info").click();
        await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);
        await expect(dirRow).not.toHaveClass(/file-list-active/);

        // Tapping the entry name navigates into the directory.
        await dirRow.locator(".file-item-name").click();
        await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    } else {
        // Clicking the entry name navigates into the directory.
        await dirRow.locator(".file-item-name").click();
        await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);

        // Return to root and double-click the row area outside the name.
        await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}/`);
        const rootDirRow = getRowLocator(page, "documents");
        await expect(rootDirRow).toBeVisible();
        await rootDirRow.dblclick();
        await expect(page).toHaveURL(`${FRONTEND_URL}/#${ROUTE_STORAGE}/documents`);
    }
});
