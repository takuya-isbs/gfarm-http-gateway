package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"mime"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Encode each path segment but keep slashes as separators.
// Map "gfarm://host:port/path" to ".gfarm/host:port/path" so reverse proxies
// do not collapse "//" into "/".
func encodePath(p string) string {
	p = strings.TrimPrefix(p, "/")
	if strings.HasPrefix(p, "gfarm://") && !strings.HasPrefix(p, "gfarm:///") {
		p = ".gfarm/" + strings.TrimPrefix(p, "gfarm://")
	}
	segs := strings.Split(p, "/")
	for i, s := range segs {
		segs[i] = url.PathEscape(s)
	}
	return strings.Join(segs, "/")
}

func formatByteData(b []byte) string {
	var v any
	if json.Unmarshal(b, &v) == nil {
		out, _ := json.MarshalIndent(v, "", "  ")
		return string(out)
	}
	return string(b)
}

func createRequest(ctx context.Context, method, requestURL string, body io.Reader) (*http.Request, error) {
	req, err := http.NewRequestWithContext(ctx, method, requestURL, body)
	if err != nil {
		return nil, fmt.Errorf("new request: %w", err)
	}

	authHeaders, err := GetAuthHeaders()
	if err != nil {
		return nil, err
	}

	for k, v := range authHeaders {
		req.Header.Set(k, v)
	}
	return req, nil
}

func handleResponse(resp *http.Response, outputFile string) error {
	defer resp.Body.Close()

	if resp.StatusCode >= 400 {
		eb, _ := io.ReadAll(resp.Body)
		return &HTTPError{
			StatusCode: resp.StatusCode,
			Message:    formatByteData(eb),
		}
	}

	if outputFile == "" {
		data, err := io.ReadAll(resp.Body)
		if err != nil {
			return fmt.Errorf("read response: %w", err)
		}
		fmt.Print(formatByteData(data))
		if isNDJSONResponse(resp) {
			if err := detectNDJSONError(data); err != nil {
				return err
			}
		}
		return nil
	}

	if outputFile == "-" {
		if _, err := io.Copy(os.Stdout, resp.Body); err != nil {
			return fmt.Errorf("stream write: %w", err)
		}
		return nil
	}

	if targetInfo, statErr := os.Stat(outputFile); statErr == nil && !targetInfo.Mode().IsRegular() {
		f, err := os.OpenFile(outputFile, os.O_WRONLY, 0)
		if err != nil {
			return fmt.Errorf("open %s: %w", outputFile, err)
		}
		if _, err := io.Copy(f, resp.Body); err != nil {
			_ = f.Close()
			return fmt.Errorf("stream write: %w", err)
		}
		if err := f.Close(); err != nil {
			return fmt.Errorf("close %s: %w", outputFile, err)
		}
		return nil
	} else if statErr != nil && !os.IsNotExist(statErr) {
		return fmt.Errorf("stat %s: %w", outputFile, statErr)
	}

	// Replace the file a symlink points to, not the symlink itself.
	outputFile, err := resolveDownloadTarget(outputFile)
	if err != nil {
		return err
	}

	dir := filepath.Dir(outputFile)
	if dir != "" && dir != "." {
		if err := os.MkdirAll(dir, DefaultDirMode); err != nil {
			return fmt.Errorf("create directory %s: %w", dir, err)
		}
	}

	f, err := os.CreateTemp(dir, ".gfarm-http-*")
	if err != nil {
		return fmt.Errorf("create temp file for %s: %w", outputFile, err)
	}
	tmpPath := f.Name()
	cleanupTemp := true
	defer func() {
		if cleanupTemp {
			_ = os.Remove(tmpPath)
		}
	}()

	if _, err := io.Copy(f, resp.Body); err != nil {
		_ = f.Close()
		return fmt.Errorf("stream write: %w", err)
	}
	mode, err := resolveDownloadFileMode(outputFile)
	if err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Chmod(mode); err != nil {
		_ = f.Close()
		return fmt.Errorf("chmod %s: %w", tmpPath, err)
	}
	if err := f.Close(); err != nil {
		return fmt.Errorf("close %s: %w", tmpPath, err)
	}
	if err := os.Rename(tmpPath, outputFile); err != nil {
		return fmt.Errorf("replace %s: %w", outputFile, err)
	}
	cleanupTemp = false

	if lm := resp.Header.Get("Last-Modified"); lm != "" {
		if t, err := time.Parse(time.RFC1123, lm); err == nil {
			_ = os.Chtimes(outputFile, t, t)
		}
	}

	return nil
}

func prepareRequestBody(data any, uploadFile string, headers map[string]string) (io.Reader, func(), error) {
	if uploadFile != "" {
		return prepareUploadBody(uploadFile, headers)
	}

	switch v := data.(type) {
	case url.Values:
		return prepareFormBody(v, headers)

	case nil:
		return nil, func() {}, nil

	default:
		return prepareJSONBody(v, headers)
	}

}

func prepareUploadBody(uploadFile string, headers map[string]string) (io.Reader, func(), error) {
	headers["Content-Type"] = "application/octet-stream"
	if uploadFile == "-" {
		return os.Stdin, func() {}, nil
	}

	f, err := os.Open(uploadFile)
	if err != nil {
		return nil, func() {}, fmt.Errorf("open %s: %w", uploadFile, err)
	}
	if st, err := f.Stat(); err == nil {
		headers["X-File-Timestamp"] = strconv.FormatInt(st.ModTime().Unix(), 10)
	}
	return f, func() { _ = f.Close() }, nil
}

func prepareJSONBody(data any, headers map[string]string) (io.Reader, func(), error) {
	raw, err := json.Marshal(data)
	if err != nil {
		return nil, func() {}, fmt.Errorf("marshal json: %w", err)
	}
	headers["Content-Type"] = "application/json"
	return bytes.NewReader(raw), func() {}, nil
}

func prepareFormBody(data url.Values, headers map[string]string) (io.Reader, func(), error) {
	headers["Content-Type"] = "application/x-www-form-urlencoded"
	return strings.NewReader(data.Encode()), func() {}, nil
}

func currentProcessUmask() os.FileMode {
	raw, err := os.ReadFile("/proc/self/status")
	if err == nil {
		for _, line := range strings.Split(string(raw), "\n") {
			if strings.HasPrefix(line, "Umask:") {
				field := strings.TrimSpace(strings.TrimPrefix(line, "Umask:"))
				if v, parseErr := strconv.ParseUint(field, 8, 32); parseErr == nil {
					return os.FileMode(v) & 0o777
				}
			}
		}
	}
	// Fail closed to 0077 (0600) if process umask cannot be determined.
	return 0o077
}

// resolveDownloadTarget follows symlinks, including a link to a missing file.
func resolveDownloadTarget(path string) (string, error) {
	for {
		resolved, err := filepath.EvalSymlinks(path)
		if err == nil {
			return resolved, nil
		}
		if !os.IsNotExist(err) {
			return "", fmt.Errorf("resolve %s: %w", path, err)
		}
		link, err := os.Readlink(path)
		if err != nil {
			// Not a symlink: a new file is created at this path.
			return path, nil
		}
		if !filepath.IsAbs(link) {
			dir, err := filepath.EvalSymlinks(filepath.Dir(path))
			if err != nil {
				return "", fmt.Errorf("resolve %s: %w", path, err)
			}
			link = filepath.Join(dir, link)
		}
		path = link
	}
}

func resolveDownloadFileMode(outputFile string) (os.FileMode, error) {
	info, err := os.Stat(outputFile)
	if err == nil {
		return info.Mode().Perm(), nil
	}
	if os.IsNotExist(err) {
		return os.FileMode(DefaultFileMode) &^ currentProcessUmask(), nil
	}
	return 0, fmt.Errorf("stat %s: %w", outputFile, err)
}

func isNDJSONResponse(resp *http.Response) bool {
	if resp == nil {
		return false
	}
	raw := strings.TrimSpace(resp.Header.Get("Content-Type"))
	if raw == "" {
		return false
	}
	mediaType, _, err := mime.ParseMediaType(raw)
	if err != nil {
		return false
	}
	return strings.EqualFold(mediaType, "application/x-ndjson")
}

// detectNDJSONError returns an error if any NDJSON line reports a failure in "error".
func detectNDJSONError(data []byte) error {
	for _, line := range bytes.Split(data, []byte("\n")) {
		trimmed := bytes.TrimSpace(line)
		if len(trimmed) == 0 || trimmed[0] != '{' {
			continue
		}
		var obj map[string]any
		if err := json.Unmarshal(trimmed, &obj); err != nil {
			continue
		}
		errVal, ok := obj["error"]
		if !ok || errVal == nil {
			continue
		}
		switch v := errVal.(type) {
		case bool:
			if v {
				return fmt.Errorf("command failed")
			}
		case string:
			if msg := strings.TrimSpace(v); msg != "" {
				return fmt.Errorf("%s", msg)
			}
		case []any:
			parts := make([]string, 0, len(v))
			for _, elem := range v {
				if s := strings.TrimSpace(fmt.Sprint(elem)); s != "" {
					parts = append(parts, s)
				}
			}
			if len(parts) > 0 {
				return fmt.Errorf("%s", strings.Join(parts, "; "))
			}
			return fmt.Errorf("command failed (exit status non-zero)")
		default:
			if msg := strings.TrimSpace(fmt.Sprint(v)); msg != "" {
				return fmt.Errorf("%s", msg)
			}
		}
	}
	return nil
}
