"""Put the prebuilt plugins into a release tree.

A module's settings template in the package can differ from the one in its sources (Playerbot Characters starts switched
off and has its own paths). The plugin has to carry the packaged one: installing it replaces the template on the server.

usage: python -I embed-plugins.py --prebuilt DIR --tree DIR --ids a,b,c
"""
import argparse
import shutil
from pathlib import Path

# Their templates are adjusted for the plugin by the Manager when it installs them.
OWN_TEMPLATES = {'companions', 'content-scaling', 'playerbots'}


def embed(prebuilt, tree, ids):
    out = tree / 'Core/prebuilt-plugins'
    out.mkdir(parents=True, exist_ok=True)
    for plugin in ids:
        shutil.copytree(prebuilt / plugin, out / plugin, dirs_exist_ok=True)
        if plugin in OWN_TEMPLATES:
            continue
        for template in (out / plugin).glob('*.conf.dist'):
            packaged = tree / 'Core/configs/modules' / template.name
            if not packaged.is_file():
                raise SystemExit(f'{plugin}: {template.name} is not in the package')
            shutil.copyfile(packaged, template)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--prebuilt', required=True, type=Path)
    parser.add_argument('--tree', required=True, type=Path)
    parser.add_argument('--ids', required=True)
    args = parser.parse_args()
    embed(args.prebuilt, args.tree, args.ids.split(','))
