import React, { createContext, useState, use, useEffect } from "react";
import PropTypes from "prop-types";

const ThemeContext = createContext();
const THEMES = ["light", "dark"];

export function useTheme() {
    return use(ThemeContext);
}

export function ThemeProvider({ children }) {
    const [theme, setTheme] = useState("");

    useEffect(() => {
        const savedTheme = localStorage.getItem("theme");
        console.debug("savedTheme", savedTheme);
        if (savedTheme) {
            setTheme(savedTheme);
        } else {
            setTheme("light");
        }
    }, []);

    useEffect(() => {
        if (THEMES.includes(theme)) {
            console.debug("useEffect", theme);
            localStorage.setItem("theme", theme);
            document.body.setAttribute("data-bs-theme", theme);
        }
    }, [theme]);

    const setDarkMode = (dark) => {
        console.debug("setDarkMode", dark);
        if (dark) {
            setTheme("dark");
        } else {
            setTheme("light");
        }
    };

    return <ThemeContext value={{ theme, setTheme, setDarkMode }}>{children}</ThemeContext>;
}

ThemeProvider.propTypes = {
    children: PropTypes.node,
};
