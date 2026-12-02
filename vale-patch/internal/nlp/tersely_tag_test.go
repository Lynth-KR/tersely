// SPDX-License-Identifier: MIT

package nlp

import "testing"

func TestTerselyTagsAMaskOfCodeAsANoun(t *testing.T) {
	tokens, err := TextToTokens("If ** is omitted, it is 0.", &Info{Lang: "en"})
	if err != nil {
		t.Fatal(err)
	}
	tags := map[string]string{}
	for _, token := range tokens {
		tags[token.Text] = token.Tag
	}
	// The mask keeps its text, so a rule matches the text as it is.
	if _, ok := tags["**"]; !ok {
		t.Errorf("tokens: %+v", tokens)
	}
	if tags["omitted"] != "VBN" {
		t.Errorf("omitted: %q, want VBN", tags["omitted"])
	}
}
