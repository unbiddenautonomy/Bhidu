"""
Print the words a speech recogniser should listen for.

    python3 -m bhidu_executive.language.vocabulary            # every word Bhidu knows
    python3 -m bhidu_executive.language.vocabulary words.txt  # the words of a model's
                                                              # list that Bhidu knows

A model's words.txt (Kaldi or Vosk, "word id" per line) can be in any script: "पानी",
"paani" and "pani" all count as the word Bhidu knows as paani. One word per line out.
"""
import argparse

from bhidu_executive.language.lexicon import Lexicon


def read_words(path):
    with open(path, encoding='utf-8') as stream:
        return [line.split()[0] for line in stream if line.strip()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0].strip())
    parser.add_argument('word_lists', nargs='*', help="a recogniser model's words.txt")
    parser.add_argument('--config', help='config folder, if not this package')
    args = parser.parse_args(argv)
    lex = Lexicon.load(args.config)
    if args.word_lists:
        candidates = [w for path in args.word_lists for w in read_words(path)]
        words = lex.vocabulary(candidates)
    else:
        words = lex.vocabulary()
    for word in dict.fromkeys(words):
        print(word)


if __name__ == '__main__':
    main()
