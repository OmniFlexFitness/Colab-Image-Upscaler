from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from app import app


class ExportTest(unittest.TestCase):
    def test_fixed_size_job_download(self):
        with TemporaryDirectory() as root:
            config = {'UPLOAD_FOLDER': root, 'OUTPUT_FOLDER': str(Path(root) / 'exports')}
            with patch.dict(app.config, config), patch('app.get_model', return_value=lambda tensor: tensor):
                image = BytesIO()
                Image.new('RGB', (8, 8)).save(image, format='PNG')
                client = app.test_client()
                def upload():
                    image.seek(0)
                    response = client.post('/upscale', data={
                        'image': (BytesIO(image.getvalue()), 'photo.png'),
                        'resolution_mode': 'fixed', 'resolution_value': '32x24',
                        'output_directory': str(Path(root) / 'custom'),
                    })
                    self.assertEqual(response.status_code, 200)
                    return response.json['results'][0]['output_path']

                first = upload()
                second = upload()
                self.assertNotEqual(first, second)
                self.assertFalse((Path(root) / 'custom').exists())
                with client.get(first) as download:
                    self.assertEqual(download.status_code, 200)
                    with Image.open(BytesIO(download.data)) as result:
                        self.assertEqual(result.size, (32, 24))
