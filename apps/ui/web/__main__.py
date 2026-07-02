"""Entry point: ``python -m apps.ui.web``

Launches the shared Gradio surface scoped to **web testing** — the desktop
device profile from the DeviceProfile registry.
"""
import argparse
import os

from aux_env.devices import DEFAULT_WEB_DEVICE, get_device
from apps.ui.app import launch


def main() -> None:
    parser = argparse.ArgumentParser(description="AUX — Web (desktop) testing surface")
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--share", action="store_true", help="Create a public Gradio share link")
    parser.add_argument(
        "--device", default=DEFAULT_WEB_DEVICE,
        help="Device profile key (default: desktop)",
    )
    args = parser.parse_args()

    device = get_device(args.device)
    # Advertise the active surface/device so device-aware code can pick it up.
    os.environ["AUX_TESTING_SURFACE"] = "web"
    os.environ["AUX_DEFAULT_DEVICE"] = device.key
    print(f"▶ Web testing surface — device: {device.label} ({device.width}×{device.height})")
    launch(port=args.port, share=args.share)


if __name__ == "__main__":
    main()
