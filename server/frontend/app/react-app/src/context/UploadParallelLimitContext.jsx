import React, { createContext, useState, use, useEffect } from "react";
import { normalizeParallelLimit } from "@utils/func";
import { PARALLEL_LIMIT } from "@utils/config";
import PropTypes from "prop-types";

const UploadParallelLimitContext = createContext();

export function useUploadParallelLimit() {
    return use(UploadParallelLimitContext);
}

export function UploadParallelLimitProvider({ children }) {
    const [parallelLimit, setParallelLimit] = useState(() => {
        const savedParallelLimit =
            typeof window !== "undefined" ? localStorage.getItem("parallelLimit") : null;
        return savedParallelLimit || String(PARALLEL_LIMIT);
    });

    useEffect(() => {
        localStorage.setItem("parallelLimit", String(normalizeParallelLimit(parallelLimit)));
    }, [parallelLimit]);

    return (
        <UploadParallelLimitContext value={{ parallelLimit, setParallelLimit }}>
            {children}
        </UploadParallelLimitContext>
    );
}

UploadParallelLimitProvider.propTypes = {
    children: PropTypes.node,
};
