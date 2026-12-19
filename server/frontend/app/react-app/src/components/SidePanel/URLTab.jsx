import React, { useEffect, useRef, useState } from "react";
import { ROUTE_STORAGE, ROUTE_DOWNLOAD } from "@utils/config";
import PropTypes from "prop-types";
import { mapGfarmUrlForApiPath } from "@utils/func";

function URLTab({ item, active }) {
    const copyLinkRef = useRef(null);
    const copyDownloadLinkRef = useRef(null);
    const copyAPILinkRef = useRef(null);
    const [copiedLink, setCopiedLink] = useState(false);
    const [copiedDownload, setCopiedDownload] = useState(false);
    const [copiedAPI, setCopiedAPI] = useState(false);
    const resetTimersRef = useRef({});

    useEffect(() => {
        return () => {
            Object.values(resetTimersRef.current).forEach((timeoutId) => {
                if (timeoutId) {
                    clearTimeout(timeoutId);
                }
            });
            resetTimersRef.current = {};
        };
    }, []);

    const handleCopy = (ref, key, setCopiedFn) => {
        if (ref?.current) {
            navigator.clipboard.writeText(ref.current.value);
            setCopiedFn(true);
            if (resetTimersRef.current[key]) {
                clearTimeout(resetTimersRef.current[key]);
            }
            resetTimersRef.current[key] = setTimeout(() => {
                setCopiedFn(false);
                resetTimersRef.current[key] = null;
            }, 2000);
        }
    };

    if (!active) return <></>;

    return (
        <div data-testid="url-tab">
            {item && (
                <div className="mt-3">
                    <label htmlFor="webui-path-input" className="form-label fw-bold">
                        Link in Web App
                    </label>
                    <div className="input-group input-group-sm">
                        <input
                            id="webui-path-input"
                            ref={copyLinkRef}
                            type="text"
                            className="form-control"
                            readOnly
                            value={`${window.location.origin}${window.location.pathname}#${ROUTE_STORAGE}/${mapGfarmUrlForApiPath(item.path)}`}
                        />
                        <button
                            className="btn btn-outline-secondary"
                            type="button"
                            onClick={() => handleCopy(copyLinkRef, "link", setCopiedLink)}
                        >
                            {copiedLink ? "Copied!" : "Copy"}
                        </button>
                    </div>
                    {item.is_file && (
                        <div className="mt-2">
                            <label htmlFor="download-path-input" className="form-label fw-bold">
                                Download Link
                            </label>
                            <div className="input-group input-group-sm">
                                <input
                                    id="download-path-input"
                                    ref={copyDownloadLinkRef}
                                    type="text"
                                    className="form-control"
                                    readOnly
                                    value={`${window.location.origin}${window.location.pathname}#${ROUTE_DOWNLOAD}/${mapGfarmUrlForApiPath(item.path)}`}
                                />
                                <button
                                    className="btn btn-outline-secondary"
                                    type="button"
                                    onClick={() =>
                                        handleCopy(
                                            copyDownloadLinkRef,
                                            "download",
                                            setCopiedDownload
                                        )
                                    }
                                >
                                    {copiedDownload ? "Copied!" : "Copy"}
                                </button>
                            </div>
                            <label
                                htmlFor="resource-path-input"
                                className="form-label fw-bold mt-2"
                            >
                                Resource Path for API
                            </label>
                            <div className="input-group input-group-sm">
                                <input
                                    id="resource-path-input"
                                    ref={copyAPILinkRef}
                                    type="text"
                                    className="form-control"
                                    readOnly
                                    value={`${window.location.origin}${window.location.pathname}file/${mapGfarmUrlForApiPath(item.path)}`}
                                />
                                <button
                                    className="btn btn-outline-secondary"
                                    type="button"
                                    onClick={() => handleCopy(copyAPILinkRef, "api", setCopiedAPI)}
                                >
                                    {copiedAPI ? "Copied!" : "Copy"}
                                </button>
                            </div>
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}

URLTab.propTypes = {
    item: PropTypes.object,
    active: PropTypes.bool,
};

export default URLTab;
