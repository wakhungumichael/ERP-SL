"""Station orchestration checks; native drivers/hardware are not simulated as verified."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from PIL import Image
import records_scan_agent as agent


class ScanAgentTests(unittest.TestCase):
    def test_only_one_agent_can_own_the_station_output_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with agent.station_lock(root):
                with self.assertRaises(ValueError):
                    with agent.station_lock(root):
                        self.fail("Second agent acquired the same folder")
            with agent.station_lock(root):
                self.assertEqual((root / ".edrms-agent.lock").stat().st_size, 1)

    def test_pending_result_upload_retries_without_running_feeder(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "scan-test.pdf"
            output.write_bytes(b"test completed bytes")
            pending = Path(directory) / ".edrms-pending-job.json"
            pending.write_text(json.dumps({"id": 12, "file": str(output)}))
            response = MagicMock()
            response.json.return_value = {"status": "completed"}
            config = {"server_url": "https://erp.example.test", "station_key": "test-only", "output_directory": directory}
            with patch("requests.post", return_value=response) as post, patch.object(agent, "scan") as scan, patch.object(agent.time, "sleep", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    agent.serve(config)
                scan.assert_not_called()
                self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertFalse(pending.exists())
            self.assertTrue(output.exists())

    def test_network_failure_keeps_pending_output_and_never_rescans(self):
        import requests
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "scan-retry.pdf"
            output.write_bytes(b"completed")
            pending = Path(directory) / ".edrms-pending-job.json"
            pending.write_text(json.dumps({"id": 13, "file": str(output)}))
            config = {"server_url": "https://erp.example.test", "station_key": "test-only", "output_directory": directory}
            with patch("requests.post", side_effect=requests.ConnectionError), patch.object(agent, "scan") as scan, patch.object(agent.time, "sleep", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    agent.serve(config)
                scan.assert_not_called()
            self.assertTrue(pending.exists())
            self.assertTrue(output.exists())

    def test_station_never_sends_key_to_plain_http_remote_host(self):
        with self.assertRaises(ValueError), patch("requests.post") as post:
            agent.serve({"server_url": "http://remote.example.test", "station_key": "test-only"})
        post.assert_not_called()

    def image(self, path, color="white"):
        Image.new("RGB", (40, 50), color).save(path, format="TIFF")

    def test_local_config_bounds_and_allowed_options(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"adapter": "sane", "device": "airscan:device", "output_directory": directory}
            path = Path(directory) / "station.json"
            path.write_text(json.dumps(config))
            self.assertEqual(agent.load_config(path)["pages"], 1)
            for invalid in ({"pages": 51}, {"timeout_seconds": True}, {"sane_options": {"output-file": "elsewhere"}},
                            {"wia_item_properties": {"name": 1}}, {"device": ""}):
                path.write_text(json.dumps({**config, **invalid}))
                with self.assertRaises(ValueError):
                    agent.load_config(path)

    def test_sane_values_are_argv_not_shell(self):
        command = agent.sane_command({"device": "net:scanner with spaces", "pages": 2,
                                      "sane_options": {"source": "ADF Duplex", "mode": "Gray", "x": 210}}, Path("staging"))
        self.assertIn("--source=ADF Duplex", command)
        self.assertIn("--device-name=net:scanner with spaces", command)
        self.assertEqual(command[-2:], ["-x", "210"])
        with patch.object(agent.subprocess, "run") as run:
            agent.run_driver(command, 30)
            self.assertNotIn("shell", run.call_args.kwargs)
            self.assertTrue(run.call_args.kwargs["check"])

    def test_completed_pages_publish_as_one_multipage_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stage = root / "stage"
            stage.mkdir()
            self.image(stage / "page-0001.tiff")
            self.image(stage / "page-0002.tiff", "black")
            result = agent.publish_job(stage, root, 2, "tiff")
            self.assertTrue(result.is_file())
            self.assertFalse((stage / "completed.tiff").exists())
            with Image.open(result) as image:
                self.assertEqual(image.n_frames, 2)

    def test_partial_and_oversize_jobs_never_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stage = root / "stage"
            stage.mkdir()
            self.image(stage / "page-0001.tiff")
            with self.assertRaises(ValueError):
                agent.publish_job(stage, root, 2)
            with patch.object(agent, "MAX_OUTPUT", 10), self.assertRaises(ValueError):
                agent.publish_job(stage, root, 1)
            self.assertEqual(list(root.glob("scan-*.tiff")), [])

    def test_failed_driver_cleans_own_staging_and_retains_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            existing = root / "original.tiff"
            self.image(existing)
            config = {"adapter": "sane", "device": "test", "pages": 1, "timeout_seconds": 20,
                      "output_directory": directory}
            with patch.object(agent, "run_driver", side_effect=agent.subprocess.TimeoutExpired("scanimage", 20)):
                with self.assertRaises(agent.subprocess.TimeoutExpired):
                    agent.scan(config)
            self.assertEqual(list(root.iterdir()), [existing])

    def test_successful_orchestration_publishes_after_driver_returns(self):
        with tempfile.TemporaryDirectory() as directory:
            def driver(argv, timeout):
                pattern = next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--batch="))
                self.image(Path(pattern % 1))
                self.assertEqual(list(Path(directory).glob("scan-*.tiff")), [])
            with patch.object(agent, "run_driver", side_effect=driver):
                result = agent.scan({"adapter": "sane", "device": "test", "pages": 1,
                                     "timeout_seconds": 20, "output_directory": directory})
            self.assertTrue(result.exists())
            self.assertEqual(list(Path(directory).glob(".edrms-scan-*")), [])
            from pypdf import PdfReader
            self.assertEqual(len(PdfReader(result).pages), 1)


if __name__ == "__main__":
    unittest.main()
