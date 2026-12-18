#!/usr/bin/env python3
"""Build picture and clip requests for AI character generators from prompts.json.

Examples:
  python prompt_builder.py                      one random request
  python prompt_builder.py -n 5                 five requests
  python prompt_builder.py -n 5 --unique        five unique requests
  python prompt_builder.py --seed 7 -n 3        the same three requests every time
  python prompt_builder.py --list               templates and every slot's options
  python prompt_builder.py --template NAME      use another template from prompts.json
  python prompt_builder.py --template all       generate requests for every template
  python prompt_builder.py --set outfit="black evening dress"
  python prompt_builder.py --json -n 2 -o out.json
"""
import argparse
import json
import random
import string
import sys
from pathlib import Path

BANK_PATH = Path(__file__).with_name("prompts.json")


class BankError(Exception):
    pass


def slots_in(template):
    return [field for _, field, _, _ in string.Formatter().parse(template) if field]


def load_bank(path):
    try:
        bank = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BankError(f"{path.name} not found at {path}")
    except json.JSONDecodeError as err:
        raise BankError(f"{path.name} is not valid JSON: {err}")

    templates = bank.get("templates") or {}
    if not templates:
        raise BankError(f"{path.name} has no templates")

    slots = bank.get("slots", {})
    fixed = bank.get("fixed", {})
    known = set(slots) | set(fixed)

    for name, template in templates.items():
        missing = [s for s in slots_in(template) if s not in known]
        if missing:
            raise BankError(f"template '{name}' uses unknown slots: {', '.join(missing)}")

    for slot, options in slots.items():
        if not options:
            raise BankError(f"slot '{slot}' has no options")

    for locked_slot in bank.get("locked", []):
        if locked_slot not in slots:
            raise BankError(f"locked slot '{locked_slot}' does not exist in slots")

    return bank


def parse_overrides(pairs, bank):
    protected = set(bank.get("fixed", {})) | set(bank.get("locked", []))
    known = set(bank.get("slots", {}))
    overrides = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not key or not value:
            raise BankError(f"--set expects SLOT=value, got: {pair}")
        if key in protected:
            raise BankError(f"slot '{key}' cannot be changed: it keeps every character an adult")
        if key not in known:
            raise BankError(f"unknown slot '{key}'. Run with --list to see the slots")
        overrides[key] = value
    return overrides


def build(bank, template_name, rng, overrides):
    template = bank["templates"][template_name]
    values = {}
    for slot in slots_in(template):
        if slot in bank.get("fixed", {}):
            values[slot] = bank["fixed"][slot]
        elif slot in overrides:
            values[slot] = overrides[slot]
        else:
            values[slot] = rng.choice(bank["slots"][slot])
    return template.format(**values)


def generate_batch(bank, template_name, count, rng, overrides, unique=False):
    if not unique:
        return [build(bank, template_name, rng, overrides) for _ in range(count)]

    results = []
    seen = set()
    max_attempts = count * 25
    attempts = 0

    while len(results) < count and attempts < max_attempts:
        attempts += 1
        item = build(bank, template_name, rng, overrides)
        if item not in seen:
            seen.add(item)
            results.append(item)

    if len(results) < count:
        print(
            f"warning: only found {len(results)} unique prompt(s) for '{template_name}' "
            f"out of {count} requested",
            file=sys.stderr,
        )
    return results


def print_list(bank):
    print(bank.get("name", "prompt bank"))
    if bank.get("note"):
        print(bank["note"])
    print("\ntemplates:")
    for name, template in bank["templates"].items():
        print(f"  {name}: {template}")
    for slot, value in bank.get("fixed", {}).items():
        print(f"\n{slot} (fixed): {value}")
    for slot, options in bank.get("slots", {}).items():
        lock = " (locked)" if slot in bank.get("locked", []) else ""
        print(f"\n{slot}{lock}:")
        for option in options:
            print(f"  - {option}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build requests for AI character generators from prompts.json.")
    parser.add_argument("-n", "--count", type=int, default=1, help="how many requests (default 1)")
    parser.add_argument("--unique", action="store_true", help="avoid duplicate prompts when count > 1")
    parser.add_argument("--template", help="template name from prompts.json, or 'all' (default: the first one)")
    parser.add_argument("--set", action="append", default=[], metavar="SLOT=VALUE",
                        help="fix a slot to your own value; repeatable")
    parser.add_argument("--seed", type=int, help="random seed for repeatable output")
    parser.add_argument("--list", action="store_true", help="show templates and slot options")
    parser.add_argument("--json", action="store_true", help="output as JSON")
    parser.add_argument("-o", "--output", type=Path, help="write output to a UTF-8 file instead of stdout")
    parser.add_argument("--bank", type=Path, default=BANK_PATH, help="path to custom prompts JSON file")
    args = parser.parse_args(argv)

    try:
        bank = load_bank(args.bank)
    except BankError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    if args.list:
        print_list(bank)
        return 0

    if args.count < 1:
        parser.error("--count must be 1 or more")

    try:
        overrides = parse_overrides(args.set, bank)
    except BankError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    rng = random.Random(args.seed)

    if args.template == "all":
        results_by_template = {
            name: generate_batch(bank, name, args.count, rng, overrides, args.unique)
            for name in bank["templates"]
        }
        if args.json:
            output_text = json.dumps(results_by_template, ensure_ascii=False, indent=2)
        else:
            sections = [
                f"[{name}]\n" + "\n\n".join(items)
                for name, items in results_by_template.items()
            ]
            output_text = "\n\n---\n\n".join(sections)
    else:
        template_name = args.template or next(iter(bank["templates"]))
        if template_name not in bank["templates"]:
            parser.error(f"unknown template '{template_name}'. Available: {', '.join(bank['templates'])}")

        results = generate_batch(bank, template_name, args.count, rng, overrides, args.unique)
        if args.json:
            output_text = json.dumps(results, ensure_ascii=False, indent=2)
        else:
            output_text = "\n\n".join(results)

    if args.output:
        args.output.write_text(output_text + "\n", encoding="utf-8")
    else:
        print(output_text)

    return 0


if __name__ == "__main__":
    sys.exit(main())
