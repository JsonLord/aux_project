"""Entry point: ``python -m apps.ui.mobile``

Launches the shared Gradio surface scoped to **mobile testing** — the phone
device profile from the DeviceProfile registry (``--device tablet`` also works).
"""
import argparse
import os

from aux_env.devices import DEFAULT_MOBILE_DEVICE, get_device
from apps.ui.app import launch


def main() -> None:
    parser = argparse.ArgumentParser(description="AUX — Mobile (phone/tablet) testing surface")
    parser.add_argument("--port", type=int, default=7861)
    parser.add_argument("--share", action="store_true", help="Create a public Gradio share link")
    parser.add_argument(
        "--device", default=DEFAULT_MOBILE_DEVICE,
        help="Device profile key: phone (default) or tablet",
    )
    args = parser.parse_args()

    device = get_device(args.device)
    if device.category != "mobile":
        parser.error(f"{device.key!r} is not a mobile device profile")
    os.environ["AUX_TESTING_SURFACE"] = "mobile"
    os.environ["AUX_DEFAULT_DEVICE"] = device.key
    print(f"▶ Mobile testing surface — device: {device.label} ({device.width}×{device.height})")
    launch(port=args.port, share=args.share)


if __name__ == "__main__":
    main()
