"""Create a labelled 3-column contact sheet from a directory of rendered PNGs."""
from pathlib import Path
import argparse
from PIL import Image, ImageDraw

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('input_dir', type=Path)
    parser.add_argument('--output', type=Path, default=None)
    parser.add_argument('--width', type=int, default=360)
    parser.add_argument('--columns', type=int, default=4)
    args = parser.parse_args()
    files = sorted(args.input_dir.glob('*.png'))
    if not files:
        raise SystemExit(f'No PNG renders in {args.input_dir}')
    cols, cell_w, cell_h = max(1, args.columns), args.width + 20, args.width + 40
    tiles = []
    for path in files:
        with Image.open(path) as source:
            image = source.convert('RGB')
            image.thumbnail((args.width, args.width))
        tile = Image.new('RGB', (cell_w, cell_h), '#e9e9e9')
        tile.paste(image, ((cell_w-image.width)//2, 4))
        ImageDraw.Draw(tile).text((10, cell_h-20), path.stem, fill='#111111')
        tiles.append(tile)
    rows = (len(tiles)+cols-1)//cols
    sheet = Image.new('RGB', (cols*cell_w, rows*cell_h), 'white')
    for i, tile in enumerate(tiles):
        sheet.paste(tile, ((i%cols)*cell_w, (i//cols)*cell_h))
    output = args.output or args.input_dir/'contact_sheet.jpg'
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, quality=92)
    print(output)

if __name__ == '__main__':
    main()
