import { useLocation } from "react-router-dom";
import { GFARM_PREFIX } from "@utils/config";

function useGetPath(urlPrefix = "/storage") {
    const location = useLocation();
    const fullPath = decodeURIComponent(location.pathname);

    let pathHead = "";
    let gfarmPath = fullPath;

    if (fullPath.startsWith(urlPrefix)) {
        pathHead = urlPrefix;
        gfarmPath = fullPath.slice(urlPrefix.length) || "/";
        if (gfarmPath.startsWith("/.gfarm/")) {
            gfarmPath = `${GFARM_PREFIX}://${gfarmPath.slice("/.gfarm/".length)}`;
        } else {
            if (gfarmPath.startsWith(`/${GFARM_PREFIX}:`)) {
                gfarmPath = gfarmPath.replace(/^\/+/, "");
            }
            gfarmPath = gfarmPath.replace(new RegExp(`^(${GFARM_PREFIX}:)/([^/])`, "i"), "$1//$2");
        }
    }

    return { pathHead, gfarmPath };
}

export default useGetPath;
