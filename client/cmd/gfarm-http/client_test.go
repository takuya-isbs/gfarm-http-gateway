package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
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
