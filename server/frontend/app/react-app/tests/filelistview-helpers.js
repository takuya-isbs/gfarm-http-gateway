const { expect } = require("@playwright/test");
const { getRowLocator, isMobileViewport } = require("./test_func");

async function scrollToItem(page, filename) {
    const mobile = isMobileViewport(page);
    const rowTestId = mobile ? `row-sm-${filename}` : `row-${filename}`;
    const scrollArea = page.getByTestId(
        mobile ? "listview-scroll-mobile" : "listview-scroll-desktop"
    );
    const row = getRowLocator(page, filename);

    await expect(scrollArea).toBeVisible();

    await scrollArea.evaluate((element) => {
        element.scrollTop = 0;
    });

    await expect
        .poll(
            () =>
                scrollArea.evaluate((element, targetRowTestId) => {
                    const candidateRow = Array.from(element.querySelectorAll("[data-testid]")).find(
                        (candidate) => candidate.getAttribute("data-testid") === targetRowTestId
                    );
                    const viewportTop = element.getBoundingClientRect().top + element.clientTop;
                    const viewportBottom = viewportTop + element.clientHeight;

                    if (candidateRow) {
                        const rowRect = candidateRow.getBoundingClientRect();
                        if (
                            rowRect.top >= viewportTop - 1 &&
                            rowRect.bottom <= viewportBottom + 1
                        ) {
                            return true;
                        }
                    }

                    const referenceRow =
                        candidateRow || element.querySelector('.file-list[data-testid^="row-"]');
                    const rowHeight = referenceRow?.getBoundingClientRect().height ?? 0;
                    // Overlap adjacent viewports by at least one row so no row is skipped.
                    const scrollStep = Math.max(
                        1,
                        Math.min(
                            Math.floor(element.clientHeight * 0.9),
                            element.clientHeight - rowHeight
                        )
                    );
                    const maxScrollTop = Math.max(0, element.scrollHeight - element.clientHeight);
                    const scrollDirection =
                        candidateRow && candidateRow.getBoundingClientRect().top < viewportTop
                            ? -1
                            : 1;
                    element.scrollTop = Math.max(
                        0,
                        Math.min(element.scrollTop + scrollDirection * scrollStep, maxScrollTop)
                    );
                    return false;
                }, rowTestId),
            {
                intervals: [25],
                timeout: 25_000,
                message: `Could not scroll to virtualized row "${filename}"`,
            }
        )
        .toBe(true);

    await expect(row).toBeVisible();
    return row;
}

async function openItemAction(page, filename, action) {
    const row = await scrollToItem(page, filename);
    await row.getByTestId("item-menu").click();
    await page.getByTestId(`${action}-menu-${filename}`).click();
}

module.exports = { openItemAction, scrollToItem };
