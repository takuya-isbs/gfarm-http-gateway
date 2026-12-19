const { test, expect } = require("./api-coverage-fixture");

const {
    setupApiMocks,
    mockEndpoint,
    findNodeByPath,
    findChildrenByPath,
    clickMenuItemFromView,
    symbolicToOctal,
    FRONTEND_URL,
    ROUTE_STORAGE,
} = require("./test_func");

let mockState = null;

async function openPermsTab(page, currentDir, filename) {
    await clickMenuItemFromView(page, filename, "permissions");

    const permstab = page.locator('[data-testid="perms-tab"]');
    const fileNode = findNodeByPath(mockState.fileStructure, `${currentDir}/${filename}`);
    const octalInput = permstab.locator("#perms-octal-input");
    await expect(octalInput).toHaveValue(symbolicToOctal(fileNode.mode_str));
    return { permstab, octalInput };
}

async function setOctal(page, currentDir, filename, octal) {
    const { permstab, octalInput } = await openPermsTab(page, currentDir, filename);
    await octalInput.fill(octal);

    const setButton = permstab.locator('[data-testid="update-perms-button"]');
    await expect(setButton).toBeVisible();

    const filepath = `${currentDir}/${filename}`;
    const updateResponse = page.waitForResponse(
        (res) =>
            res.request().method() === "PUT" && new URL(res.url()).pathname === `/attr${filepath}`
    );
    await setButton.click();
    return await updateResponse;
}

// === Tests ===

test.beforeEach(async ({ context }) => {
    mockState = await setupApiMocks(context);
});

test.afterEach(() => {
    expect(mockState.unhandledRequests).toEqual([]);
});

// ID: WEB-PERM-001
test("Updates file permissions using the octal input", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";
    const filepath = `${currentDirectory}/${targetFile}`;
    const expectedMode = "777";

    const calls = await mockEndpoint(page, "PUT", `/attr${filepath}`, {
        statusCode: 200,
        contentType: "text/plain",
        response: "",
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const response = await setOctal(page, currentDirectory, targetFile, expectedMode);
    expect(response.status()).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0].json).toEqual({ Mode: expectedMode });
});

// ID: WEB-PERM-002
test("Applies the sticky bit when updating a directory's permissions", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetDir = "documents";
    const filepath = `${currentDirectory}/${targetDir}`;
    const expectedMode = "1777";

    const calls = await mockEndpoint(page, "PUT", `/attr${filepath}`, {
        statusCode: 200,
        contentType: "text/plain",
        response: "",
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const response = await setOctal(page, currentDirectory, targetDir, expectedMode);
    expect(response.status()).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0].json).toEqual({ Mode: expectedMode });
});

// ID: WEB-PERM-003
test("Syncs checkboxes with octal input and hide sticky bit for files", async ({ page }) => {
    const currentDirectory = "/documents";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const { permstab, octalInput } = await openPermsTab(page, currentDirectory, "report.docx");
    await expect(permstab.locator("#perm-sticky")).not.toBeVisible();

    await permstab.locator("#perm-owner-x").check();
    await permstab.locator("#perm-group-w").check();
    await expect(octalInput).toHaveValue("764");

    await octalInput.fill("600");
    await expect(permstab.locator("#perm-owner-r")).toBeChecked();
    await expect(permstab.locator("#perm-owner-w")).toBeChecked();
    await expect(permstab.locator("#perm-owner-x")).not.toBeChecked();
    await expect(permstab.locator("#perm-group-r")).not.toBeChecked();
});

// ID: WEB-PERM-004
test("Displays an error notification when permission update fails", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetDir = "documents";
    const filepath = `${currentDirectory}/${targetDir}`;
    const expectedMode = "1777";

    const calls = await mockEndpoint(page, "PUT", `/attr${filepath}`, {
        statusCode: 500,
        contentType: "application/json",
        response: JSON.stringify({
            detail: { command: "gfchmod", message: "error test", stdout: "", stderr: [] },
        }),
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);

    const response = await setOctal(page, currentDirectory, targetDir, expectedMode);
    expect(response.status()).toBe(500);
    expect(calls).toHaveLength(1);
    expect(calls[0].json).toEqual({ Mode: expectedMode });

    const errorNotification = page.locator('[data-testid^="notification-"]');
    await expect(errorNotification).toBeVisible();
    await expect(errorNotification).toContainText("500");
    await expect(errorNotification).toContainText("error test");
});

// ID: WEB-PERM-005
test("Normalizes leading zeros in Mode returned by GET /attr after updating permissions", async ({
    page,
}) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";
    const filepath = `${currentDirectory}/${targetFile}`;
    let currentMode = "0644";

    await page.route(`**/attr${filepath}*`, async (route, request) => {
        if (request.method() === "GET") {
            return await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({
                    File: filepath,
                    Filetype: "regular file",
                    Size: 1228800,
                    Mode: currentMode,
                    Ncopy: 1,
                    Access: "2025-05-15T10:30:00Z",
                    AccessSeconds: 1747305000,
                    AccessNanos: 0,
                    Modify: "2025-05-15T10:30:00Z",
                    ModifySeconds: 1747305000,
                    ModifyNanos: 0,
                    Change: "2025-05-15T10:30:00Z",
                    ChangeSeconds: 1747305000,
                    ChangeNanos: 0,
                    Uid: "user1",
                    Gid: "users",
                    MetadataHost: "test-host.local",
                    MetadataPort: "601",
                    MetadataUser: "testuser",
                    Cksum: "123456",
                    CksumType: "test",
                }),
            });
        }
        if (request.method() === "PUT") {
            const payload = request.postDataJSON();
            currentMode = payload.Mode.padStart(4, "0");
            return await route.fulfill({
                status: 200,
                contentType: "text/plain",
                body: "",
            });
        }
        return await route.fallback();
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);
    await clickMenuItemFromView(page, targetFile, "permissions");

    const permstab = page.getByTestId("perms-tab");
    const octalInput = permstab.locator("#perms-octal-input");
    await expect(octalInput).toHaveValue("644");

    await octalInput.fill("640");
    await permstab.getByTestId("update-perms-button").click();
    await expect(octalInput).toHaveValue("640");
    await expect(permstab.locator("#perm-other-r")).not.toBeChecked();
});

// ID: WEB-PERM-006
test("Confirms before switching tabs with unsaved permission changes", async ({ page }) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);
    await clickMenuItemFromView(page, targetFile, "permissions");

    const sidepanel = page.getByTestId("sidepanel");
    const permstab = page.getByTestId("perms-tab");
    const octalInput = permstab.locator("#perms-octal-input");
    await expect(octalInput).toHaveValue("644");

    // Edit permission without saving
    await permstab.locator("#perm-other-r").uncheck();
    await expect(octalInput).toHaveValue("640");

    // Attempt to switch to Detail tab -> confirmation modal appears
    await sidepanel.getByRole("button", { name: "Detail" }).click();
    const confirmModal = page.getByTestId("unsaved-changes-modal");
    await expect(confirmModal).toBeVisible();

    // Cancel keeps Perms tab and unsaved value
    await confirmModal.getByTestId("modal-button-cancel").click();
    await expect(confirmModal).not.toBeVisible();
    await expect(permstab).toBeVisible();
    await expect(octalInput).toHaveValue("640");

    // Switch again and confirm discard -> switches to Detail tab and resets unsaved edits
    await sidepanel.getByRole("button", { name: "Detail" }).click();
    await expect(confirmModal).toBeVisible();
    await confirmModal.getByTestId("modal-button-confirm").click();
    await expect(confirmModal).not.toBeVisible();
    await expect(page.getByTestId("detail-Path")).toBeVisible();

    // Returning to Perms tab shows saved value and no confirmation
    await sidepanel.getByRole("button", { name: "Perms" }).click();
    await expect(octalInput).toHaveValue("644");

    // Switching tabs without unsaved changes does not show confirmation
    await sidepanel.getByRole("button", { name: "Detail" }).click();
    await expect(confirmModal).not.toBeVisible();
    await expect(page.getByTestId("detail-Path")).toBeVisible();
});

// ID: WEB-PERM-007
test("Closes SidePanel without confirmation even with unsaved permission changes", async ({
    page,
}) => {
    const currentDirectory = "/documents";
    const targetFile = "report.docx";

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);
    await clickMenuItemFromView(page, targetFile, "permissions");

    const sidepanel = page.getByTestId("sidepanel");
    const permstab = page.getByTestId("perms-tab");
    await permstab.locator("#perm-other-r").uncheck();

    await sidepanel.locator(".btn-close").click();
    await expect(page.getByTestId("unsaved-changes-modal")).not.toBeVisible();
    await expect(sidepanel).toHaveClass(/hide/);
});

// ID: WEB-PERM-008
test("Disables mode and ACL editing for symbolic links without requesting GET /acl", async ({
    page,
}) => {
    const currentDirectory = "/documents";
    const symlinkName = "link-to-report";
    const symlinkPath = `${currentDirectory}/${symlinkName}`;
    let aclRequests = 0;

    const dirChildren = findChildrenByPath(mockState.fileStructure, currentDirectory);
    dirChildren.push({
        mode_str: "lrwxrwxrwx",
        is_file: false,
        is_dir: false,
        is_sym: true,
        linkname: `${currentDirectory}/report.docx`,
        nlink: 1,
        uname: "user1",
        gname: "users",
        size: 22,
        mtime: 1717243200,
        mtime_str: "Jun  1 12:00:00 2025",
        name: symlinkName,
        path: symlinkPath,
    });

    await page.route(`**/acl${symlinkPath}*`, async (route) => {
        aclRequests += 1;
        await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({ acl: [] }),
        });
    });

    await page.goto(`${FRONTEND_URL}/#${ROUTE_STORAGE}${currentDirectory}`);
    await clickMenuItemFromView(page, symlinkName, "permissions");

    const sidepanel = page.getByTestId("sidepanel");
    const permstab = page.getByTestId("perms-tab");
    await expect(permstab).toBeVisible();
    await expect(permstab.locator("#perms-octal-input")).toBeDisabled();
    await expect(permstab.getByTestId("update-perms-button")).toBeDisabled();

    for (const who of ["owner", "group", "other"]) {
        for (const perm of ["r", "w", "x"]) {
            const checkbox = permstab.locator(`#perm-${who}-${perm}`);
            await expect(checkbox).toBeChecked();
            await expect(checkbox).toBeDisabled();
        }
    }

    await sidepanel.getByRole("button", { name: "ACL" }).click();
    const acltab = page.getByTestId("acl-tab");
    await expect(acltab).toBeVisible();
    await expect(acltab.getByTestId("add-acl-button")).toBeDisabled();
    await expect(acltab.getByTestId("update-acl-button")).toBeDisabled();
    expect(aclRequests).toBe(0);
});
