// SPDX-License-Identifier: MIT

package nlp

import (
	"strings"

	"github.com/jdkato/prose/v3/tag"
)

// maskWord is the word that the tagger reads in place of code that Vale filled with `*`.
//
// The tagger reads a mask such as `**` as punctuation.
// So a sentence such as `If ** is omitted` loses its subject, and the tagger reads `omitted` as an adjective.
// A noun keeps the subject, and the tagger reads `omitted` as a participle.
// On dreamor, Japtang and Tersely, `code` and `x` gave the same tags.
// The words `it`, `foo`, `name` and `X` made the tagger read a word after `be` as a participle where it is none.
const maskWord = "code"

// isMask tells whether a token is code that Vale filled with `*`.
func isMask(text string) bool {
	return text != "" && strings.Trim(text, "*") == ""
}

// tagMasked tags tokens as `tagger.TagTokens` does, but the tagger reads each mask as `maskWord`.
// The text of each token stays, so a rule matches the same text, and only the tags differ.
func tagMasked(tagger tag.Interface, tokens []tag.Token) {
	var masked []int
	var texts []string
	for i := range tokens {
		if isMask(tokens[i].Text) {
			masked = append(masked, i)
			texts = append(texts, tokens[i].Text)
			tokens[i].Text = maskWord
		}
	}
	tagger.TagTokens(tokens)
	for k, i := range masked {
		tokens[i].Text = texts[k]
	}
}
