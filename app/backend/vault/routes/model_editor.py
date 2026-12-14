"""Open and save the model of a Vault costume."""
import struct
import subprocess
import zipfile
from xml.etree.ElementTree import ParseError

from flask import Blueprint, jsonify, request
from vault.model_editor import edit

model_editor_bp = Blueprint('model_editor', __name__, url_prefix='/api/mex/model-editor')


@model_editor_bp.post('/open', defaults={'save': False})
@model_editor_bp.post('/save', defaults={'save': True})
def model_editor(save):
    try:
        return jsonify(edit(request.get_json(), save=save))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except subprocess.TimeoutExpired:
        return jsonify(error='The model converter timed out. Try again.'), 408
    except OSError:
        return jsonify(error='Could not read or write the model. Check the skin and available disk space.'), 400
    except (KeyError, TypeError, AttributeError, IndexError, struct.error, ParseError, zipfile.BadZipFile):
        return jsonify(error='Invalid request or unsupported costume layout.'), 400
