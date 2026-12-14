package main

import (
	"crypto/tls"
	"net/http"
	"os"
)

func main() {
	opts, rest := parseGlobal()
	if opts.showVersion {
		PrintVersion()
		return
	}
	if len(rest) == 0 {
		showRootHelp()
		os.Exit(1)
	}
	command := rest[0]
	args := rest[1:]

	tr := &http.Transport{
		Proxy: http.ProxyFromEnvironment,
	}
	if opts.insecure {
		tr.TLSClientConfig = &tls.Config{InsecureSkipVerify: true} //nolint:gosec
	}
	httpClient := &http.Client{Transport: tr}

	client := NewClient(mustBaseURL(), opts.verbose, opts.insecure, httpClient)
	client.Timeout = opts.timeout

	execCommand(client, command, args)
}
