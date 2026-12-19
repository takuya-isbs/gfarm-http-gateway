import React, { useEffect, useRef } from "react";
import { ESCAPED_PREFIX_FOR_REGEX, RE_HAS_SCHEME_PREFIX, normalizeGfarmUrl } from "@utils/func";
import PropTypes from "prop-types";

const RE_SCHEME_AUTHORITY = new RegExp(`^/?(${ESCAPED_PREFIX_FOR_REGEX}://[^/]+)`, "i");

const getAuthorityRoot = (path) => {
    const m = RE_SCHEME_AUTHORITY.exec(path);
    return m?.[1] ?? null;
};

const splitGfarmPath = (input) => {
    const path = String(input || "");
    const root = getAuthorityRoot(path); // "prefix://authority/"
    if (root) {
        const after = path.replace(/^\/?/, "").slice(root.length); // strip optional "/" then root
        const tail = after.split("/").filter(Boolean);
        return [root, ...tail];
    }
    if (RE_HAS_SCHEME_PREFIX.test(path)) {
        const normalized = normalizeGfarmUrl(path);
        return normalized.split("/").filter(Boolean);
    }
    // Relative path
    return path.split("/").filter(Boolean);
};

function CurrentDirView({ currentDir, onNavigate }) {
    // const parts = currentDir.split("/").filter(Boolean); // remove empty strings
    const parts = splitGfarmPath(currentDir);
    const navRef = useRef(null);

    useEffect(() => {
        if (navRef.current) {
            navRef.current.scrollTop = navRef.current.scrollHeight;
        }
    }, [currentDir]);

    return (
        <nav
            ref={navRef}
            aria-label="breadcrumb"
            className="always-show-scrollbar"
            style={{ maxHeight: "min(25vh, 10rem)", overflowY: "scroll" }}
        >
            <ol
                className="breadcrumb d-block mb-0"
                style={{ "--bs-breadcrumb-divider": "''" }}
            >
                <li className="breadcrumb-item d-inline-block align-middle ps-0">
                    <button
                        type="button"
                        className="btn p-0 align-baseline"
                        onClick={() => {
                            onNavigate("/");
                        }}
                    >
                        <img
                            src={
                                (typeof window !== "undefined" &&
                                    window.__GFARM_UI__?.logoUrl) ||
                                "./assets/ui/logo"
                            }
                            alt="Logo"
                            width="30"
                            height="30"
                            className="d-inline-block align-text-top"
                        />
                    </button>
                    <span className="text-muted mx-1">/</span>
                </li>
                {parts.map((part, index) => {
                    const joined = parts.slice(0, index + 1).join("/");
                    const path = RE_HAS_SCHEME_PREFIX.test(parts[0]) ? joined : "/" + joined;
                    return (
                        <li
                            key={path}
                            className="breadcrumb-item d-inline-block align-middle mw-100 ps-0 me-1"
                            style={{ minWidth: 0 }}
                        >
                            <button
                                type="button"
                                className="btn p-0 text-break text-start align-baseline"
                                style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}
                                onClick={() => {
                                    onNavigate(path);
                                }}
                            >
                                {`${part}/`}
                            </button>
                        </li>
                    );
                })}
            </ol>
        </nav>
    );
}

export default CurrentDirView;

CurrentDirView.propTypes = {
    currentDir: PropTypes.string,
    onNavigate: PropTypes.func,
};
