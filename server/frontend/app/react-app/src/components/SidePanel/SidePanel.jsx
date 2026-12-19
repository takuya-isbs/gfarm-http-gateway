import React, { useEffect, useState } from "react";
import "@css/SidePanel.css";
import ACLTab from "@components/SidePanel/ACLTab";
import DetailTab from "@components/SidePanel/DetailTab";
import URLTab from "@components/SidePanel/URLTab";
import PermsTab from "@components/SidePanel/PermsTab";
import ModalWindow from "@components/Modal/Modal";
import useGetAttr from "@hooks/useGetAttr";
import useGetAcl from "@hooks/useGetAcl";
import { useNotifications } from "@context/NotificationContext";
import PropTypes from "prop-types";

function UnsavedChangesModal({ onCancel, onConfirm }) {
    const [visible, setVisible] = useState(true);
    const [action, setAction] = useState(null);

    useEffect(() => {
        if (!visible) {
            if (action === "confirm") {
                onConfirm();
            } else {
                onCancel();
            }
        }
    }, [visible, action, onConfirm, onCancel]);

    return (
        <ModalWindow
            testid="unsaved-changes-modal"
            show={visible}
            onCancel={() => {
                setAction("cancel");
                setVisible(false);
            }}
            onConfirm={() => {
                setAction("confirm");
                setVisible(false);
            }}
            cancelText="Cancel"
            confirmText="Discard"
            title={<h5 className="modal-title">Unsaved Changes</h5>}
        >
            <p className="mb-0">
                You have unsaved changes. Are you sure you want to switch tabs and discard them?
            </p>
        </ModalWindow>
    );
}

UnsavedChangesModal.propTypes = {
    onCancel: PropTypes.func.isRequired,
    onConfirm: PropTypes.func.isRequired,
};

function SidePanel({ show, item, onHide, showTab = "detail" }) {
    const [activeTab, setActiveTab] = useState("detail");
    const [permsDirty, setPermsDirty] = useState(false);
    const [aclDirty, setAclDirty] = useState(false);
    const [pendingTab, setPendingTab] = useState(null);
    const { detailContent, getAttrError, refreshAttr, attrLoading } = useGetAttr(
        show ? item : null,
        true,
        true
    );
    const isSymlink = Boolean(item?.is_sym || detailContent?.LinkPath);
    const { aclData, aclError, refreshAcl, aclLoading } = useGetAcl(
        show && item && !item.is_sym ? item : null
    );
    const { addNotification } = useNotifications();
    const tabs = [
        { key: "detail", label: "Detail" },
        { key: "perms", label: "Perms" },
        { key: "acl", label: "ACL" },
        { key: "url", label: "URL" },
    ];

    useEffect(() => {
        setActiveTab(showTab);
        setPendingTab(null);
    }, [showTab, item]);

    useEffect(() => {
        if (!show) {
            setPendingTab(null);
            setPermsDirty(false);
            setAclDirty(false);
        }
    }, [show]);

    const hasUnsavedChanges =
        (activeTab === "perms" && permsDirty) || (activeTab === "acl" && aclDirty);

    const handleTabClick = (key) => {
        if (key === activeTab) return;
        if (hasUnsavedChanges) {
            setPendingTab(key);
            return;
        }
        setActiveTab(key);
    };

    useEffect(() => {
        if (getAttrError) {
            console.error("getAttribute failed:", getAttrError);
            addNotification("Detail", getAttrError, "error");
        }
    }, [getAttrError, addNotification]);

    useEffect(() => {
        if (aclError) {
            addNotification("ACL", aclError, "error");
        }
    }, [aclError, addNotification]);

    return (
        <>
            <div
                className={`custom-sidepanel ${!show ? "hide" : ""}`}
                style={{ maxWidth: "100vw", width: "400px", zIndex: 1050 }}
                data-testid="sidepanel"
            >
                <div className="d-flex justify-content-between align-items-center p-3 border-bottom">
                    {item && <h5 className="m-0 text-truncate">{item.name}</h5>}
                    <button className="btn-close" onClick={onHide}></button>
                </div>
                <div className="px-3 pt-2">
                    <ul className="nav nav-tabs">
                        {tabs.map(({ key, label }) => (
                            <li className="nav-item" key={key}>
                                <button
                                    className={`nav-link ${activeTab === key ? "active" : ""}`}
                                    onClick={() => handleTabClick(key)}
                                >
                                    {label}
                                </button>
                            </li>
                        ))}
                    </ul>
                </div>
                <div
                    className="px-3 py-2 overflow-auto"
                    style={{ maxHeight: "calc(100% - 100px)" }}
                >
                    {attrLoading || aclLoading ? (
                        <div className="d-flex justify-content-center align-items-center">
                            <div className="spinner-border" role="status" aria-hidden="true" />
                        </div>
                    ) : (
                        <div>
                            <DetailTab
                                item={item}
                                active={activeTab === "detail"}
                                detailContent={detailContent}
                                refreshAttr={refreshAttr}
                            />
                            <PermsTab
                                item={item}
                                active={Boolean(show) && activeTab === "perms"}
                                detailContent={detailContent}
                                isSymlink={isSymlink}
                                refreshAttr={refreshAttr}
                                refreshAcl={refreshAcl}
                                onDirtyChange={setPermsDirty}
                            />
                            <ACLTab
                                item={item}
                                active={Boolean(show) && activeTab === "acl"}
                                aclData={aclData}
                                aclError={aclError}
                                isSymlink={isSymlink}
                                refreshAcl={refreshAcl}
                                refreshAttr={refreshAttr}
                                onDirtyChange={setAclDirty}
                            />
                            <URLTab item={item} active={activeTab === "url"} />
                        </div>
                    )}
                </div>
            </div>
            {pendingTab !== null && (
                <UnsavedChangesModal
                    onCancel={() => setPendingTab(null)}
                    onConfirm={() => {
                        const nextTab = pendingTab;
                        setPendingTab(null);
                        if (nextTab) setActiveTab(nextTab);
                    }}
                />
            )}
        </>
    );
}

export default SidePanel;

SidePanel.propTypes = {
    show: PropTypes.bool,
    item: PropTypes.object,
    onHide: PropTypes.func,
    showTab: PropTypes.string,
};
