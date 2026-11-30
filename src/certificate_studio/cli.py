"""Single-certificate command line entry point."""
import argparse
import json
import logging
from pathlib import Path
from .models import Template
from .core.renderer import render

def main() -> int:
    parser=argparse.ArgumentParser(description='Certificate Studio - Automated Document Composition Engine')
    parser.add_argument('--template',type=Path,required=True)
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--background',type=Path)
    parser.add_argument('--fit',choices=['contain','cover'])
    parser.add_argument('--output-dir',type=Path,default=Path('output'))
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(levelname)s: %(message)s')
    try:
        render(Template.load(args.template),json.loads(args.data.read_text(encoding='utf-8')),
               args.output_dir/'certificate.pdf',args.background,args.fit)
    except (ValueError,OSError,KeyError,TypeError) as exc:
        parser.exit(2,f'Falha na geração: {exc}\n')
    return 0
