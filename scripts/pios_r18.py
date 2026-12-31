"""Manual offline research only."""
import argparse
import os
import tempfile


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(PYTHON_DOTENV_DISABLED='1',TRADERBRIDGE_LOG_DIR=tmp)
        from utils.bootstrap import setup_runtime
        setup_runtime()
        from data.pios_validation_snapshot import audit
        parser=argparse.ArgumentParser()
        subs=parser.add_subparsers(required=True)
        def command(name,fn,fields):
            sub=subs.add_parser(name)
            sub.set_defaults(fn=fn)
            for field in fields.split():
                sub.add_argument('--'+field,required=True)
            return sub
        command('audit',audit,'cache-db vix-db as-of output-dir').add_argument('--synthetic',action='store_true')
        args=vars(parser.parse_args())
        args.pop('fn')(**args)


if __name__=='__main__':
    main()
