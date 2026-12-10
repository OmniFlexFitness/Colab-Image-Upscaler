from flask import Flask, render_template, request, jsonify, send_from_directory, url_for
import re
from tempfile import TemporaryDirectory
from uuid import uuid4
from pathlib import Path
from werkzeug.utils import secure_filename
from src.upscaler import upscale_image as upscale_image_processor, load_config
from super_image import EdsrModel

app = Flask(__name__, static_folder='static')

# Load configuration
config = load_config()
app.config['UPLOAD_FOLDER'] = config.get('import_path', 'images/input')
app.config['OUTPUT_FOLDER'] = config.get('export_path', 'images/output')

# Ensure directories exist
Path(app.config['UPLOAD_FOLDER']).mkdir(parents=True, exist_ok=True)
Path(app.config['OUTPUT_FOLDER']).mkdir(parents=True, exist_ok=True)

# Cache for loaded models
loaded_models = {}

def get_model(model_name, scale):
    """Loads a model or retrieves it from cache."""
    model_key = f"{model_name}_{scale}"
    if model_key not in loaded_models:
        print(f"Loading model: {model_name} with scale x{scale}...")
        try:
            loaded_models[model_key] = EdsrModel.from_pretrained(model_name, scale=scale)
            print("Model loaded successfully.")
        except Exception as e:
            print(f"Error loading model: {e}")
            return None
    return loaded_models[model_key]

@app.route('/')
def index():
    """Serves the main HTML page."""
    return render_template('index.html')

@app.route('/config')
def get_config():
    """Provides the initial configuration to the frontend."""
    return jsonify(config)

@app.route('/outputs/<uuid:job_id>/<filename>')
def job_output(job_id, filename):
    root = Path(app.config['OUTPUT_FOLDER']).resolve()
    return send_from_directory(root / str(job_id), filename)


@app.route('/outputs/<filename>')
def uploaded_file(filename):
    # Keep download links for exports made before job folders were introduced.
    return send_from_directory(Path(app.config['OUTPUT_FOLDER']).resolve(), filename)


@app.route('/upscale', methods=['POST'])
def upscale():
    """Handles multiple image uploads and the upscaling process."""
    if 'image' not in request.files:
        return jsonify({'error': 'No image files provided'}), 400

    files = request.files.getlist('image')
    if not files or all(file.filename == '' for file in files):
        return jsonify({'error': 'No selected files'}), 400

    results = []
    form = request.form
    mode = form.get('resolution_mode', config.get('resolution_mode', 'multiplier'))
    value = str(form.get('resolution_value', config.get('resolution_value', 2))).strip()
    export_format = form.get('export_format', config.get('export_format', 'png')).lower()
    if export_format not in {'png', 'jpg', 'jpeg'}:
        return jsonify(error='Choose PNG or JPG.'), 400
    if mode == 'fixed':
        if not re.fullmatch(r'[1-9][0-9]{0,4}x[1-9][0-9]{0,4}', value):
            return jsonify(error='Enter the output size as WIDTHxHEIGHT.'), 400
        width, height = map(int, value.split('x'))
        if width * height > 32_000_000:
            return jsonify(error='Choose an output size of at most 32 megapixels.'), 400
        scale = 2
    elif mode == 'multiplier' and value in {'2', '3', '4'}:
        scale = int(value)
    else:
        return jsonify(error='Choose an available model scale (2, 3 or 4).'), 400

    model_name = form.get('model_name') or config.get('model_name')
    if not model_name or not re.fullmatch(r'[\w-]+/[\w.-]+', model_name) or '..' in model_name:
        return jsonify(error='Choose a model using its owner/name identifier.'), 400

    job_id = uuid4()
    output_dir = Path(app.config['OUTPUT_FOLDER']).resolve() / str(job_id)
    settings = dict(export_path=output_dir, export_format=export_format,
                    resolution_mode=mode, resolution_value=value)
    model = get_model(model_name, scale)
    with TemporaryDirectory(dir=app.config['UPLOAD_FOLDER']) as staging:
        for file in files:
            filename = secure_filename(file.filename or '')
            if not filename:
                continue
            if model is None:
                results.append(dict(original=filename, error='Failed to load the specified model.'))
                continue
            try:
                upload_path = Path(staging) / filename
                file.save(upload_path)
                output_path = upscale_image_processor(upload_path, model, settings)
                if output_path is None:
                    raise ValueError('Invalid image')
                results.append(dict(original=filename, output_path=url_for(
                    'job_output', job_id=job_id, filename=output_path.name)))
            except Exception:
                app.logger.exception('Image processing failed')
                results.append(dict(original=filename, error='Failed to upscale image.'))

    if not results:
        return jsonify({'error': 'No files were processed successfully.'}), 500

    return jsonify({'results': results})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8084)
