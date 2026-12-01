"""External image references shared by COLLADA model imports."""

from pathlib import PureWindowsPath
from urllib.parse import unquote
from xml.dom import Node
from xml.dom.expatbuilder import ExpatBuilderNS


class _DaeBuilder(ExpatBuilderNS):
    def start_doctype_decl_handler(self, name, system_id, public_id, has_subset):
        raise ValueError('A COLLADA model cannot contain a document type declaration.')


def parse_dae(data):
    """Read COLLADA XML without DTDs, preserving its original namespace prefixes."""
    root = _DaeBuilder().parseString(data).documentElement
    if root.localName != 'COLLADA':
        raise ValueError('The .dae file must be a COLLADA model.')
    return root


def element_children(node, name):
    return (child for child in node.childNodes
            if child.nodeType == Node.ELEMENT_NODE and child.localName == name)


def _text(node):
    return ''.join(child.data for child in node.childNodes
                   if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE))


def external_images(root):
    """Yield each external path element, original path and basename."""
    for library in element_children(root, 'library_images'):
        for image in element_children(library, 'image'):
            for source in element_children(image, 'init_from'):
                node = next(element_children(source, 'ref'), source)
                path = _text(node)
                value = path.strip()
                if value and not value.lower().startswith('data:'):
                    # Exporters write relative paths, Windows paths and percent-escaped file URIs.
                    if value[:5].lower() == 'file:':
                        value = value[5:]
                    yield node, path, PureWindowsPath(unquote(value)).name


def set_image_path(node, path):
    for child in list(node.childNodes):
        node.removeChild(child).unlink()
    node.appendChild(node.ownerDocument.createTextNode(path))
