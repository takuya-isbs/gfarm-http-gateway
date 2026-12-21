package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

// ID: CLI-UNIT-001
func TestAPIChmodUsesPut(t *testing.T) {
	t.Setenv("GFARM_SASL_USER", "anonymous")
	t.Setenv("GFARM_SASL_PASSWORD", "")

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPut {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		if r.URL.Path != "/attr/tmp/test-file" {
			t.Errorf("unexpected request path %q", r.URL.Path)
		}
		var body map[string]string
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("decode request body: %v", err)
		}
		if body["Mode"] != "0751" {
			t.Errorf("unexpected mode %q", body["Mode"])
		}
		w.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	client := NewClient(server.URL, false, false, server.Client())
	if err := client.cmdChmod("0751", "/tmp/test-file"); err != nil {
		t.Fatalf("cmdChmod returned an error: %v", err)
	}
}

// ID: CLI-UNIT-002
func TestAPICopyUsesPut(t *testing.T) {
	t.Setenv("GFARM_SASL_USER", "anonymous")
	t.Setenv("GFARM_SASL_PASSWORD", "")

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPut {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		if r.URL.Path != "/copy" {
			t.Errorf("unexpected request path %q", r.URL.Path)
		}
		var body map[string]string
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("decode request body: %v", err)
		}
		if body["source"] != "/tmp/source" || body["destination"] != "/tmp/destination" {
			t.Errorf("unexpected copy body %v", body)
		}
		w.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	client := NewClient(server.URL, false, false, server.Client())
	if err := client.cmdCopy("/tmp/source", "/tmp/destination"); err != nil {
		t.Fatalf("cmdCopy returned an error: %v", err)
	}
}

// ID: CLI-UNIT-003
func TestAPISetfaclUsesPut(t *testing.T) {
	t.Setenv("GFARM_SASL_USER", "anonymous")
	t.Setenv("GFARM_SASL_PASSWORD", "")

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPut {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		if r.URL.Path != "/acl/tmp/test-file" {
			t.Errorf("unexpected request path %q", r.URL.Path)
		}
		var body struct {
			ACL []struct {
				ACLType  string          `json:"acl_type"`
				ACLName  string          `json:"acl_name"`
				ACLPerms map[string]bool `json:"acl_perms"`
			} `json:"acl"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Errorf("decode request body: %v", err)
		}
		if len(body.ACL) != 1 || body.ACL[0].ACLType != "user" || body.ACL[0].ACLName != "user1" {
			t.Errorf("unexpected acl body %+v", body.ACL)
		} else if !body.ACL[0].ACLPerms["r"] || !body.ACL[0].ACLPerms["w"] || !body.ACL[0].ACLPerms["x"] {
			t.Errorf("unexpected acl perms %+v", body.ACL[0].ACLPerms)
		}
		w.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	client := NewClient(server.URL, false, false, server.Client())
	if err := client.cmdSetfacl("/tmp/test-file", "user:user1:rwx"); err != nil {
		t.Fatalf("cmdSetfacl returned an error: %v", err)
	}
}

// ID: CLI-UNIT-004
func TestUnitLogRequestRedactsAuthorization(t *testing.T) {
	reader, writer, err := os.Pipe()
	if err != nil {
		t.Fatalf("create pipe: %v", err)
	}
	originalStderr := os.Stderr
	os.Stderr = writer
	defer func() {
		os.Stderr = originalStderr
		_ = reader.Close()
		_ = writer.Close()
	}()

	request := httptest.NewRequest(http.MethodGet, "http://example.test/", nil)
	request.Header.Set("Authorization", "Bearer secret-token")
	client := NewClient("http://example.test", true, false, http.DefaultClient)
	client.logRequest(request)
	if err := writer.Close(); err != nil {
		t.Fatalf("close pipe writer: %v", err)
	}

	output, err := io.ReadAll(reader)
	if err != nil {
		t.Fatalf("read captured log: %v", err)
	}
	if strings.Contains(string(output), "secret-token") {
		t.Fatal("request log exposed the authorization value")
	}
	if !strings.Contains(string(output), "Authorization: [redacted]") {
		t.Fatal("request log did not mark the authorization value as redacted")
	}
}

// ID: CLI-UNIT-005
func TestEncodePathWithJapaneseSpaceAndNewline(t *testing.T) {
	input := "/tmp/日本語 ディレクトリ/改行\nファイル.txt"
	got := encodePath(input)
	want := "tmp/%E6%97%A5%E6%9C%AC%E8%AA%9E%20%E3%83%87%E3%82%A3%E3%83%AC%E3%82%AF%E3%83%88%E3%83%AA/%E6%94%B9%E8%A1%8C%0A%E3%83%95%E3%82%A1%E3%82%A4%E3%83%AB.txt"
	if got != want {
		t.Fatalf("encodePath(%q) = %q, want %q", input, got, want)
	}
}

// ID: CLI-UNIT-009
func TestUnitEncodePathMapsGfarmURLToDotGfarm(t *testing.T) {
	if got, want := encodePath("gfarm://c1:601/tmp/a"), ".gfarm/c1:601/tmp/a"; got != want {
		t.Fatalf("encodePath(gfarm://) = %q, want %q", got, want)
	}
	if got, want := encodePath("gfarm:///tmp/a"), "gfarm:///tmp/a"; got != want {
		t.Fatalf("encodePath(gfarm:///) = %q, want %q", got, want)
	}
}

// ID: CLI-UNIT-006
func TestUnitParseGlobalTimeout(t *testing.T) {
	cases := []struct {
		name        string
		args        []string
		env         map[string]string
		wantTimeout time.Duration
		wantErr     bool
	}{
		{
			name:        "default timeout",
			args:        []string{"ls", "/"},
			wantTimeout: DefaultTimeout,
		},
		{
			name:        "env duration",
			args:        []string{"ls", "/"},
			env:         map[string]string{"GFARM_HTTP_CLI_MAX_TIME": "2m"},
			wantTimeout: 2 * time.Minute,
		},
		{
			name:        "env zero disables timeout",
			args:        []string{"ls", "/"},
			env:         map[string]string{"GFARM_HTTP_CLI_MAX_TIME": "0"},
			wantTimeout: 0,
		},
		{
			name:        "flag overrides env",
			args:        []string{"-k", "--max-time", "5m", "download", "/a", "/b"},
			env:         map[string]string{"GFARM_HTTP_CLI_MAX_TIME": "10s"},
			wantTimeout: 5 * time.Minute,
		},
		{
			name:        "flag equals syntax",
			args:        []string{"--max-time=1h", "upload", "/a", "/b"},
			wantTimeout: time.Hour,
		},
		{
			name:        "short flag -m with integer seconds",
			args:        []string{"-m", "10", "download", "/a", "/b"},
			wantTimeout: 10 * time.Second,
		},
		{
			name:        "combined short flag -km with decimal seconds",
			args:        []string{"-km", "2.5", "download", "/a", "/b"},
			wantTimeout: 2500 * time.Millisecond,
		},
		{
			name:        "flag zero duration disables timeout",
			args:        []string{"--max-time", "0s", "download", "/a", "/b"},
			wantTimeout: 0,
		},
		{
			name:    "negative flag rejected",
			args:    []string{"--max-time", "-1s", "ls", "/"},
			wantErr: true,
		},
		{
			name:    "invalid flag rejected",
			args:    []string{"--max-time", "not-a-duration", "ls", "/"},
			wantErr: true,
		},
		{
			name:    "empty flag rejected",
			args:    []string{"--max-time", "", "ls", "/"},
			wantErr: true,
		},
		{
			name:    "missing flag value rejected",
			args:    []string{"--max-time"},
			wantErr: true,
		},
		{
			name:    "negative env rejected",
			args:    []string{"ls", "/"},
			env:     map[string]string{"GFARM_HTTP_CLI_MAX_TIME": "-5s"},
			wantErr: true,
		},
		{
			name:    "invalid env rejected",
			args:    []string{"ls", "/"},
			env:     map[string]string{"GFARM_HTTP_CLI_MAX_TIME": "invalid"},
			wantErr: true,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			getenv := func(k string) string {
				if tc.env == nil {
					return ""
				}
				return tc.env[k]
			}
			opts, _, err := parseGlobalArgs(tc.args, getenv)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("expected error, got nil (timeout=%v)", opts.timeout)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if opts.timeout != tc.wantTimeout {
				t.Fatalf("timeout = %v, want %v", opts.timeout, tc.wantTimeout)
			}
		})
	}
}

// ID: CLI-UNIT-007
func TestUnitMakeHTTPRequestTimeoutExceeded(t *testing.T) {
	t.Setenv("GFARM_SASL_USER", "anonymous")
	t.Setenv("GFARM_SASL_PASSWORD", "")

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-time.After(200 * time.Millisecond):
			w.WriteHeader(http.StatusOK)
		case <-r.Context().Done():
		}
	}))
	defer server.Close()

	client := NewClient(server.URL, false, false, server.Client())
	client.Timeout = 30 * time.Millisecond
	err := client.makeHTTPRequest(http.MethodGet, server.URL+"/conf/me", nil, nil, "", "")
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("expected context.DeadlineExceeded, got %v", err)
	}
}

// ID: CLI-UNIT-008
func TestUnitMakeHTTPRequestTimeoutDisabled(t *testing.T) {
	t.Setenv("GFARM_SASL_USER", "anonymous")
	t.Setenv("GFARM_SASL_PASSWORD", "")

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(60 * time.Millisecond)
		w.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	client := NewClient(server.URL, false, false, server.Client())
	client.Timeout = 0
	if err := client.makeHTTPRequest(http.MethodGet, server.URL+"/conf/me", nil, nil, "", ""); err != nil {
		t.Fatalf("expected success with disabled timeout, got %v", err)
	}
}

// ID: CLI-UNIT-010
func TestUnitParseACLText(t *testing.T) {
	cases := []struct {
		name      string
		input     string
		wantCount int
		wantErr   bool
	}{
		{
			name:      "skips comments and blank lines",
			input:     "# comment\n\nuser:alice:rwx\n",
			wantCount: 1,
		},
		{
			name:      "supports default prefixes",
			input:     "default:user:alice:r-x\nd:group:grp:r--\n",
			wantCount: 2,
		},
		{
			name:    "rejects missing colon fields",
			input:   "user:alice\n",
			wantErr: true,
		},
		{
			name:    "rejects invalid permission character",
			input:   "user:alice:rwz\n",
			wantErr: true,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := parseAclText(tc.input)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("expected error for %q, got nil", tc.input)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			entries, ok := got["acl"].([]map[string]any)
			if !ok {
				t.Fatalf("acl field missing or wrong type: %T", got["acl"])
			}
			if len(entries) != tc.wantCount {
				t.Fatalf("entry count = %d, want %d", len(entries), tc.wantCount)
			}
		})
	}
}

// ID: CLI-UNIT-011
// New test: no existing test checks NDJSON stream error lines in handleResponse.
func TestUnitHandleResponseNDJSONError(t *testing.T) {
	cases := []struct {
		name        string
		contentType string
		outputFile  string
		body        string
		wantErr     bool
		wantSubstr  string
	}{
		{
			name:        "succeeds on normal done line",
			contentType: "application/x-ndjson; charset=utf-8",
			outputFile:  "",
			body:        "{\"copied\":10,\"total\":10}\n{\"done\":true}\n",
			wantErr:     false,
		},
		{
			name:        "succeeds when error field is empty",
			contentType: "application/x-ndjson",
			outputFile:  "",
			body:        "{\"error\":\"\"}\n",
			wantErr:     false,
		},
		{
			name:        "fails on copy string error line",
			contentType: "application/x-ndjson",
			outputFile:  "",
			body:        "{\"copied\":5,\"total\":10}\n{\"error\":\"permission denied\"}\n",
			wantErr:     true,
			wantSubstr:  "permission denied",
		},
		{
			name:        "fails on copy string error with charset parameter",
			contentType: "application/x-ndjson; charset=utf-8",
			outputFile:  "",
			body:        "{\"copied\":5,\"total\":10}\n{\"error\":\"permission denied\"}\n",
			wantErr:     true,
			wantSubstr:  "permission denied",
		},
		{
			name:        "fails on gfptar empty error array",
			contentType: "application/x-ndjson",
			outputFile:  "",
			body:        "{\"message\":\"\",\"error\":[]}\n",
			wantErr:     true,
			wantSubstr:  "command failed",
		},
		{
			name:        "ignores normal JSON with error string",
			contentType: "application/json",
			outputFile:  "",
			body:        "{\"error\":\"permission denied\"}\n",
			wantErr:     false,
		},
		{
			name:        "ignores similar media type application/x-ndjson-extra",
			contentType: "application/x-ndjson-extra",
			outputFile:  "",
			body:        "{\"error\":\"permission denied\"}\n",
			wantErr:     false,
		},
		{
			name:        "streams stdout without NDJSON error inspection",
			contentType: "application/x-ndjson",
			outputFile:  "-",
			body:        "{\"error\":\"permission denied\"}\n",
			wantErr:     false,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			hdr := make(http.Header)
			if tc.contentType != "" {
				hdr.Set("Content-Type", tc.contentType)
			}
			resp := &http.Response{
				StatusCode: http.StatusOK,
				Body:       io.NopCloser(strings.NewReader(tc.body)),
				Header:     hdr,
			}
			err := handleResponse(resp, tc.outputFile)
			if (err != nil) != tc.wantErr {
				t.Fatalf("handleResponse() err = %v, wantErr %v", err, tc.wantErr)
			}
			if tc.wantErr && tc.wantSubstr != "" && !strings.Contains(err.Error(), tc.wantSubstr) {
				t.Fatalf("handleResponse() err = %q, want substring %q", err.Error(), tc.wantSubstr)
			}
		})
	}
}
