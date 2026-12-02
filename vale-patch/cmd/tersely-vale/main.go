// SPDX-License-Identifier: MIT

// Command tersely-vale reads documents with Vale, and writes what Vale reads in each: its blocks, its sentences, its
// lists and its alerts.
//
// Usage:
//
//	tersely-vale --config .vale.ini < documents.json > read.json
//
// The input is a JSON array of {"name", "text"} objects.
// The extension of a name tells how Vale reads the text, as the extension of a file does.
// The output is a JSON array of `lint.TerselyDoc`, in the order of the input.
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"runtime"
	"sync"

	"github.com/vale-cli/vale/v3/internal/core"
	"github.com/vale-cli/vale/v3/internal/lint"
)

// valeVersion is the version of Vale under the command, which the build sets.
var valeVersion = "dev"

// A document is one input: a name and a text.
type document struct {
	Name string `json:"name"`
	Text string `json:"text"`
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "tersely-vale:", err)
		os.Exit(2)
	}
}

func run() error {
	ini := flag.String("config", "", "the .vale.ini to read")
	version := flag.Bool("version", false, "print the version of Vale")
	flag.Parse()
	if *version {
		fmt.Println(valeVersion)
		return nil
	}
	if *ini == "" {
		return fmt.Errorf("--config is required")
	}

	var docs []document
	if err := json.NewDecoder(os.Stdin).Decode(&docs); err != nil {
		return fmt.Errorf("the input is not a JSON array of documents: %w", err)
	}

	cfg, err := core.ReadPipeline(&core.CLIFlags{Path: *ini}, false)
	if err != nil {
		return err
	}

	// A linter reads one document at a time, because the blocks come through its hook.
	// Each worker has a linter of its own.
	workers := min(runtime.NumCPU(), max(len(docs), 1))
	linters := make([]*lint.Linter, workers)
	for i := range linters {
		if linters[i], err = lint.NewLinter(cfg); err != nil {
			return err
		}
	}

	out := make([]lint.TerselyDoc, len(docs))
	errs := make([]error, len(docs))
	jobs := make(chan int)
	var wg sync.WaitGroup
	for _, l := range linters {
		wg.Add(1)
		go func(l *lint.Linter) {
			defer wg.Done()
			for i := range jobs {
				out[i], errs[i] = l.TerselyRead(docs[i].Name, docs[i].Text)
			}
		}(l)
	}
	for i := range docs {
		jobs <- i
	}
	close(jobs)
	wg.Wait()

	for i, e := range errs {
		if e != nil {
			return fmt.Errorf("%s: %w", docs[i].Name, e)
		}
	}
	enc := json.NewEncoder(os.Stdout)
	enc.SetEscapeHTML(false)
	return enc.Encode(out)
}
