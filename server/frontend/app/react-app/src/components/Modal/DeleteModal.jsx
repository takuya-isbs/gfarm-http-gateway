import React, { useState, useEffect } from "react";
import ModalWindow from "@components/Modal/Modal";
import { useNotifications } from "@context/NotificationContext";
import { useOverlay } from "@context/OverlayContext";
import removeItems from "@utils/remove";
import PropTypes from "prop-types";

function DeleteModal({ hideModalComponent, itemsToDelete, clearItemsToDelete, refresh }) {
    const title = "Delete";
    const [visible, setVisible] = useState(true);
    const { addNotification } = useNotifications();
    const { showOverlay, hideOverlay } = useOverlay();

    useEffect(() => {
        if (!visible) {
            hideModalComponent();
        }
    }, [visible, hideModalComponent]);

    const handleDelete = () => {
        const deleteFile = async () => {
            setVisible(false);
            showOverlay("Deleting files... please wait");
            const error = await removeItems(itemsToDelete, refresh);
            hideOverlay();
            if (error) addNotification(title, error, "error");
            clearItemsToDelete();
        };
        deleteFile();
        return true;
    };

    return (
        <div>
            <ModalWindow
                testid="delete-modal"
                show={visible}
                onCancel={() => {
                    clearItemsToDelete();
                    setVisible(false);
                }}
                onConfirm={handleDelete}
                confirmText="Delete"
                title={
                    <div>
                        <p className="modal-title">
                            Are you sure you want to permanently delete the following files?
                        </p>
                    </div>
                }
            >
                <div>
                    <ul>
                        {itemsToDelete.map((file) => (
                            <li key={file.path ?? file.name}>
                                &quot;{file.name}&quot; {file.is_dir && "and its contents"}
                            </li>
                        ))}
                    </ul>
                </div>
            </ModalWindow>
        </div>
    );
}

export default DeleteModal;

DeleteModal.propTypes = {
    hideModalComponent: PropTypes.func,
    itemsToDelete: PropTypes.array,
    clearItemsToDelete: PropTypes.func,
    refresh: PropTypes.func,
};
