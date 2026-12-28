import argparse
ap=argparse.ArgumentParser(); ap.add_argument("--name", default="world"); a=ap.parse_args(); print("hello", a.name)
