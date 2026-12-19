import React, { useState, useEffect, useMemo } from "react";
import changeMode from "@utils/changeMode";
import { useNotifications } from "@context/NotificationContext";
import PropTypes from "prop-types";

function parseOctal(octalStr) {
    let octal = parseInt(octalStr, 8);
    if (isNaN(octal)) return null;
    let special = (octal >> 9) & 7;
    let owner = (octal >> 6) & 7;
    let group = (octal >> 3) & 7;
    let other = octal & 7;
    return {
        owner: { r: !!(owner & 4), w: !!(owner & 2), x: !!(owner & 1) },
        group: { r: !!(group & 4), w: !!(group & 2), x: !!(group & 1) },
        other: { r: !!(other & 4), w: !!(other & 2), x: !!(other & 1) },
        special: {
            sticky: !!(special & 1),
        },
    };
}

function permissionsToOctal(p) {
    let special = p.special.sticky ? 1 : 0;
    let owner = (p.owner.r ? 4 : 0) | (p.owner.w ? 2 : 0) | (p.owner.x ? 1 : 0);
    let group = (p.group.r ? 4 : 0) | (p.group.w ? 2 : 0) | (p.group.x ? 1 : 0);
    let other = (p.other.r ? 4 : 0) | (p.other.w ? 2 : 0) | (p.other.x ? 1 : 0);
    return `${special}${owner}${group}${other}`.replace(/^0+/, "") || "0";
}

function PermsTab({
    item,
    active,
    detailContent,
    isSymlink: isSymlinkProp,
    refreshAttr,
    refreshAcl,
    onDirtyChange,
}) {
    const title = "Perms";
    const { addNotification } = useNotifications();
    const isSymlink = Boolean(isSymlinkProp ?? (item?.is_sym || detailContent?.LinkPath));
    const [octal, setOctal] = useState("644");
    const [permissions, setPermissions] = useState({
        owner: { r: true, w: true, x: false },
        group: { r: true, w: false, x: false },
        other: { r: true, w: false, x: false },
        special: { sticky: false },
    });

    const savedOctal = useMemo(() => {
        if (!detailContent?.Mode) return null;
        const parsed = parseOctal(detailContent.Mode);
        return parsed ? permissionsToOctal(parsed) : detailContent.Mode;
    }, [detailContent]);

    useEffect(() => {
        if (detailContent) {
            const parsed = parseOctal(detailContent.Mode);
            if (parsed) {
                setPermissions(parsed);
                setOctal(permissionsToOctal(parsed));
            } else {
                setOctal(detailContent.Mode);
            }
        }
    }, [detailContent, active]);

    const isDirty = !isSymlink && active && savedOctal !== null && octal !== savedOctal;

    useEffect(() => {
        onDirtyChange?.(isDirty);
    }, [isDirty, onDirtyChange]);

    const handleOctalChange = (rawValue) => {
        const nextOctal = rawValue.replace(/[^\d]/g, "").slice(0, 4);
        setOctal(nextOctal);
        const parsed = parseOctal(nextOctal);
        if (parsed) {
            setPermissions(parsed);
        }
    };

    const toggle = (who, perm) => {
        const next = {
            ...permissions,
            [who]: { ...permissions[who], [perm]: !permissions[who][perm] },
        };
        setPermissions(next);
        setOctal(permissionsToOctal(next));
    };

    const toggleSpecial = (bit) => {
        const next = {
            ...permissions,
            special: { ...permissions.special, [bit]: !permissions.special[bit] },
        };
        setPermissions(next);
        setOctal(permissionsToOctal(next));
    };

    const handleApply = async () => {
        if (isSymlink) return;
        const error = await changeMode(item.path, octal);
        if (error) addNotification(title, error, "error");
        refreshAttr();
        refreshAcl();
    };

    if (!active) return null;

    return (
        <div data-testid="perms-tab">
            <div className="mt-3">
                <label htmlFor="perms-octal-input" className="form-label fw-bold">
                    Input Octal:
                </label>
                <input
                    id="perms-octal-input"
                    type="text"
                    value={octal}
                    onChange={(e) => handleOctalChange(e.target.value)}
                    className="form-control form-control-sm"
                    placeholder="e.g. 755"
                    disabled={isSymlink}
                />
            </div>

            <div className="mt-2">
                <table className="table table-sm">
                    <thead>
                        <tr>
                            <th colSpan="4" className="fw-bold">
                                or select permissions below
                            </th>
                        </tr>
                        <tr>
                            <th></th>
                            <th>R</th>
                            <th>W</th>
                            <th>X</th>
                        </tr>
                    </thead>
                    <tbody>
                        {["owner", "group", "other"].map((name) => (
                            <tr key={name}>
                                <th scope="row" className="text-capitalize">
                                    {name}
                                </th>
                                {["r", "w", "x"].map((perm) => (
                                    <td key={perm}>
                                        <input
                                            type="checkbox"
                                            className="form-check-input"
                                            checked={isSymlink ? true : permissions[name][perm]}
                                            onChange={() => toggle(name, perm)}
                                            id={`perm-${name}-${perm}`}
                                            disabled={isSymlink}
                                        />
                                    </td>
                                ))}
                            </tr>
                        ))}
                        {item.is_dir && (
                            <>
                                <tr>
                                    <th></th>
                                    <td colSpan={3}></td>
                                </tr>
                                <tr>
                                    <th>Sticky Bit</th>
                                    <td colSpan={3}>
                                        <input
                                            type="checkbox"
                                            className="form-check-input"
                                            checked={permissions.special.sticky}
                                            onChange={() => toggleSpecial("sticky")}
                                            id="perm-sticky"
                                        />
                                    </td>
                                </tr>
                            </>
                        )}
                    </tbody>
                </table>
            </div>

            <div className="text-end mt-4">
                <button
                    className="btn btn-sm btn-primary"
                    onClick={handleApply}
                    data-testid="update-perms-button"
                    disabled={isSymlink}
                >
                    Update
                </button>
            </div>
        </div>
    );
}

export default PermsTab;

PermsTab.propTypes = {
    item: PropTypes.object,
    active: PropTypes.bool,
    detailContent: PropTypes.object,
    isSymlink: PropTypes.bool,
    refreshAttr: PropTypes.func,
    refreshAcl: PropTypes.func,
    onDirtyChange: PropTypes.func,
};
