"""
PowerPoint Converter for Jupyter Notebooks
Converts Jupyter notebooks to PowerPoint presentations using KULeuven template

LaTeX in markdown cells ($...$, $$...$$, \\begin{equation}...\\end{equation})
is converted to native, editable PowerPoint equations (Office Math / OMML)
via LaTeX -> MathML (latex2mathml) -> OMML (mathml2omml).

Usage:
    python .github/common/convert-to-pptx.py               # all course notebooks
    python .github/common/convert-to-pptx.py nb1.ipynb ... # only these notebooks
"""

import base64
import io
import sys
import nbformat as nbf
from glob import glob
from lxml import etree
import latex2mathml.converter
import mathml2omml
from power_pptx import Presentation
from power_pptx.util import Inches, Pt
from power_pptx.dml.color import RGBColor
from power_pptx.enum.text import PP_ALIGN, MSO_AUTO_SIZE
from power_pptx.enum.dml import MSO_THEME_COLOR
from power_pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, PP_PLACEHOLDER, MSO_SHAPE_TYPE
from PIL import UnidentifiedImageError
from IPython.lib.latextools import latex_to_png
import copy
from power_pptx.shapes.autoshape import Shape
from bs4 import BeautifulSoup
import re

# Collect a list of all notebooks in the content folder (or the ones given on the command line)
if len(sys.argv) > 1:
    notebooks = sys.argv[1:]
else:
    notebooks = glob("ToegepasteAnalogeElektronica/*.ipynb", recursive=True)
    notebooks+= glob("AnalogeElektronica2/*.ipynb", recursive=True)
    notebooks+= glob("AnalogDesignTechniques/*.ipynb", recursive=True)
    #notebooks+= glob("MicroEnNanoTechnologie/*.ipynb", recursive=True)

# Display equations in fragment cells: True = picture rendered by LaTeX (dvipng),
# False = editable PowerPoint equation. If LaTeX fails, the equation is used anyway.
DISPLAY_MATH_AS_PNG = True

#slidetemplate="./.github/common/KULeuventemplate.pptx"
#slidetemplate="./.github/common/KULeuven_600TEMPLATE.pptx"
slidetemplate="./.github/common/PowerPoint_600jaar_template.pptx"

KUL_layout_title=0
KUL_layout_subtitle=1
KUL_layout_outline=9
KUL_layout_fig=2   # was 4 maar dan lukt het toevoegen van een tekstvak niet meer, mogelijk omdat er al een tekstvak in de template zit
KUL_layout_code=3
KUL_layout_text=6
KUL_layout_mdtext=6
KUL_layout_statement=11
KUL_layout_end=10

lines_per_chunk=11


prs = Presentation(slidetemplate)
body_left, body_top, body_width, body_height=Inches(1), Inches(0.59), prs.slide_width-Inches(1.5), Inches(6.2)

report_all_shapes_in_template=True
if report_all_shapes_in_template:
    for i1,lay in enumerate(prs.slide_layouts):
        slide = prs.slides.add_slide(lay)
        print(i1, len(slide.shapes))
        for i2,shap in enumerate(slide.shapes):
            if shap.shape_type==14:
                print("---",i2,shap.shape_type,shap.placeholder_format.type)
            else:
                print("---",i2,shap.shape_type) 
        for shape in slide.placeholders:
            print('.  %d %s' % (shape.placeholder_format.idx, shape.name))

def clone_shape(shape, left=body_left, top=body_top, width=body_width, height=body_height,idcounter=0):
    """Add a duplicate of `shape` to the slide on which it appears."""
    sp = shape._sp
    spTree = sp.getparent()
    new_sp = copy.deepcopy(sp)
    spTree.append(new_sp)
    new_shape = Shape(new_sp, None)
    #new_shape.shape_id = shape.shape_id + 1345 +idcounter # Ensure a unique shape ID. AttributeError: property 'shape_id' of 'Shape' object has no setter
    new_shape.left = left
    new_shape.top = top
    new_shape.width = width
    new_shape.height = height
    return new_shape
    """  van een andere bron: mogelijk dit gebruiken als we meer fragments willen kopieren
        new_el = copy.deepcopy(shape.element)
        spTree.shapes._spTree.insert_element_before(new_el, "p:extLst") # in de bron was de eerste spTree de besteming-slide
        new_shape = spTree.shapes[-1]  # in de bron was de eerste spTree de besteming-slide
    """

def maketitle(cell,slide):
    if "KULeuvenSlides" in cell.get('metadata', {}):
        if "slide_title" in cell.metadata.get('KULeuvenSlides', {}):
            st = process_latex_in_text(cell.metadata.KULeuvenSlides["slide_title"])
            slide.shapes.title.text=st.replace("<BR>","\n")
            slide.shapes.title.text_frame.fit_text(font_family="Arial",max_size=32,bold=True, font_file=r".github/common/fonts/arialbd.ttf")         

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
NS_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"

LATEX_UNICODE_MAP = {
    # Greek letters (lowercase)
    r'\alpha': 'α', r'\beta': 'β', r'\gamma': 'γ', r'\delta': 'δ',
    r'\epsilon': 'ε', r'\varepsilon': 'ε', r'\zeta': 'ζ', r'\eta': 'η',
    r'\theta': 'θ', r'\vartheta': 'ϑ', r'\iota': 'ι', r'\kappa': 'κ',
    r'\lambda': 'λ', r'\mu': 'μ', r'\nu': 'ν', r'\xi': 'ξ',
    r'\pi': 'π', r'\varpi': 'ϖ', r'\rho': 'ρ', r'\varrho': 'ϱ',
    r'\sigma': 'σ', r'\varsigma': 'ς', r'\tau': 'τ', r'\upsilon': 'υ',
    r'\phi': 'φ', r'\varphi': 'φ', r'\chi': 'χ', r'\psi': 'ψ', r'\omega': 'ω',

    # Greek letters (uppercase)
    r'\Alpha': 'Α', r'\Beta': 'Β', r'\Gamma': 'Γ', r'\Delta': 'Δ',
    r'\Epsilon': 'Ε', r'\Zeta': 'Ζ', r'\Eta': 'Η', r'\Theta': 'Θ',
    r'\Iota': 'Ι', r'\Kappa': 'Κ', r'\Lambda': 'Λ', r'\Mu': 'Μ',
    r'\Nu': 'Ν', r'\Xi': 'Ξ', r'\Pi': 'Π', r'\Rho': 'Ρ',
    r'\Sigma': 'Σ', r'\Tau': 'Τ', r'\Upsilon': 'Υ', r'\Phi': 'Φ',
    r'\Chi': 'Χ', r'\Psi': 'Ψ', r'\Omega': 'Ω',

    # Mathematical operators
    r'\pm': '±', r'\mp': '∓', r'\times': '×', r'\div': '÷',
    r'\cdot': '·', r'\bullet': '•', r'\circ': '∘', r'\ast': '∗',
    r'\star': '⋆', r'\dagger': '†', r'\ddagger': '‡', r'\cap': '∩',
    r'\cup': '∪', r'\uplus': '⊎', r'\sqcap': '⊓', r'\sqcup': '⊔',
    r'\vee': '∨', r'\wedge': '∧', r'\oplus': '⊕', r'\ominus': '⊖',
    r'\otimes': '⊗', r'\oslash': '⊘', r'\odot': '⊙', r'\bigcirc': '◯',
    r'\diamond': '⋄', r'\bigtriangleup': '△', r'\bigtriangledown': '▽',
    r'\triangleleft': '◁', r'\triangleright': '▷', r'\lhd': '⊲', r'\rhd': '⊳',
    r'\unlhd': '⊴', r'\unrhd': '⊵', r'\amalg': '⨿',

    # Relations
    r'\leq': '≤', r'\le': '≤', r'\geq': '≥', r'\ge': '≥', r'\equiv': '≡', r'\models': '⊨',
    r'\prec': '≺', r'\succ': '≻', r'\sim': '∼', r'\perp': '⊥',
    r'\preceq': '⪯', r'\succeq': '⪰', r'\simeq': '≃', r'\mid': '∣',
    r'\ll': '≪', r'\gg': '≫', r'\asymp': '≍', r'\parallel': '∥',
    r'\subset': '⊂', r'\supset': '⊃', r'\approx': '≈', r'\bowtie': '⋈',
    r'\subseteq': '⊆', r'\supseteq': '⊇', r'\cong': '≅', r'\sqsubset': '⊏',
    r'\sqsupset': '⊐', r'\neq': '≠', r'\ne': '≠', r'\smile': '⌣', r'\sqsubseteq': '⊑',
    r'\sqsupseteq': '⊒', r'\doteq': '≐', r'\frown': '⌢', r'\in': '∈',
    r'\ni': '∋', r'\propto': '∝', r'\vdash': '⊢', r'\dashv': '⊣',

    # Arrows
    r'\leftarrow': '←', r'\gets': '←', r'\rightarrow': '→', r'\to': '→',
    r'\leftrightarrow': '↔', r'\uparrow': '↑', r'\downarrow': '↓',
    r'\updownarrow': '↕', r'\Leftarrow': '⇐', r'\Rightarrow': '⇒',
    r'\Leftrightarrow': '⇔', r'\Uparrow': '⇑', r'\Downarrow': '⇓',
    r'\Updownarrow': '⇕', r'\mapsto': '↦', r'\longmapsto': '⟼',
    r'\hookleftarrow': '↩', r'\hookrightarrow': '↪', r'\leftharpoonup': '↼',
    r'\leftharpoondown': '↽', r'\rightharpoonup': '⇀', r'\rightharpoondown': '⇁',
    r'\rightleftharpoons': '⇌', r'\leadsto': '⇝',

    # Miscellaneous symbols
    r'\infty': '∞', r'\aleph': 'ℵ', r'\hbar': 'ℏ', r'\imath': 'ı',
    r'\jmath': 'ȷ', r'\ell': 'ℓ', r'\wp': '℘', r'\Re': 'ℜ', r'\Im': 'ℑ',
    r'\mho': '℧', r'\prime': '′', r'\emptyset': '∅', r'\nabla': '∇',
    r'\surd': '√', r'\partial': '∂', r'\top': '⊤', r'\bot': '⊥',
    r'\vdots': '⋮', r'\ddots': '⋱', r'\cdots': '⋯', r'\ldots': '…', r'\dots': '…',
    r'\heartsuit': '♡', r'\diamondsuit': '♢',
    r'\clubsuit': '♣', r'\spadesuit': '♠', r'\neg': '¬', r'\flat': '♭',
    r'\natural': '♮', r'\sharp': '♯', r'\angle': '∠', r'\degree': '°',

    # Mathematical functions
    r'\sin': 'sin', r'\cos': 'cos', r'\tan': 'tan', r'\cot': 'cot',
    r'\sec': 'sec', r'\csc': 'csc', r'\arcsin': 'arcsin', r'\arccos': 'arccos',
    r'\arctan': 'arctan', r'\sinh': 'sinh', r'\cosh': 'cosh', r'\tanh': 'tanh',
    r'\coth': 'coth', r'\exp': 'exp', r'\log': 'log', r'\ln': 'ln',
    r'\det': 'det', r'\gcd': 'gcd', r'\lcm': 'lcm', r'\lim': 'lim',
    r'\liminf': 'lim inf', r'\limsup': 'lim sup', r'\max': 'max', r'\min': 'min',
    r'\sup': 'sup', r'\inf': 'inf', r'\arg': 'arg', r'\ker': 'ker',
    r'\dim': 'dim', r'\hom': 'hom', r'\deg': 'deg',

    # Large operators
    r'\sum': '∑', r'\prod': '∏', r'\coprod': '∐', r'\int': '∫',
    r'\oint': '∮', r'\iint': '∬', r'\iiint': '∭', r'\iiiint': '⨌',
    r'\idotsint': '∫⋯∫', r'\bigcup': '⋃', r'\bigcap': '⋂',
    r'\biguplus': '⨄', r'\bigsqcup': '⨆', r'\bigvee': '⋁',
    r'\bigwedge': '⋀', r'\bigodot': '⨀', r'\bigotimes': '⨂',
    r'\bigoplus': '⨁',

    # Delimiters and spacing
    r'\langle': '⟨', r'\rangle': '⟩', r'\lceil': '⌈', r'\rceil': '⌉',
    r'\lfloor': '⌊', r'\rfloor': '⌋', r'\left': '', r'\right': '',
    r'\quad': '  ', r'\qquad': '    ', r'\displaystyle': '',
}

LATEX_UNICODE_FRACTIONS = {
    r'\frac{1}{2}': '½', r'\frac{1}{3}': '⅓', r'\frac{2}{3}': '⅔',
    r'\frac{1}{4}': '¼', r'\frac{3}{4}': '¾', r'\frac{1}{5}': '⅕',
    r'\frac{2}{5}': '⅖', r'\frac{3}{5}': '⅗', r'\frac{4}{5}': '⅘',
    r'\frac{1}{6}': '⅙', r'\frac{5}{6}': '⅚', r'\frac{1}{7}': '⅐',
    r'\frac{1}{8}': '⅛', r'\frac{3}{8}': '⅜', r'\frac{5}{8}': '⅝',
    r'\frac{7}{8}': '⅞', r'\frac{1}{9}': '⅑', r'\frac{1}{10}': '⅒',
}

UNICODE_SUPERSCRIPTS = dict(zip("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ"))
UNICODE_SUBSCRIPTS = dict(zip("0123456789+-=()aeoxhklmnpst", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜ"))

DISPLAY_MATH_PATTERN = re.compile(
    r'\$\$(?P<dollar>.+?)\$\$|\\begin\{(?P<env>equation\*?|align\*?|gather\*?)\}(?P<body>.+?)\\end\{(?P=env)\}',
    re.DOTALL)


def clean_latex(latex):
    """Remove LaTeX commands that only matter for numbering or cross-references.

    Parameters
    ----------
    latex : str
        LaTeX math source without the surrounding ``$`` delimiters.

    Returns
    -------
    str
        The source without ``\\label{...}``, ``\\tag{...}``, ``\\nonumber`` and
        ``\\notag``, with line breaks replaced by spaces and outer whitespace stripped.
    """
    latex = re.sub(r'\\(label|tag)\s*\{[^{}]*\}', '', latex)
    latex = re.sub(r'\\(nonumber|notag)\b', '', latex)
    return latex.replace('\n', ' ').strip()


def latex_to_unicode(latex_text):
    """Approximate LaTeX math with plain Unicode text.

    Used where real equations are impossible (slide titles, which are fitted
    with ``fit_text``) and as fallback text for viewers without Office Math.

    Parameters
    ----------
    latex_text : str
        LaTeX math source without the surrounding ``$`` delimiters.

    Returns
    -------
    str
        Unicode approximation: symbols are mapped to Unicode characters, simple
        fractions become ``a/b`` and sub/superscripts become Unicode
        sub/superscript characters when available (otherwise ``_x`` / ``^x``).
    """
    result = clean_latex(latex_text)
    for latex_cmd, symbol in LATEX_UNICODE_FRACTIONS.items():
        result = result.replace(latex_cmd, symbol)
    result = re.sub(r'\\(?:mathrm|text|textrm|mathit|mathbf|boldsymbol|operatorname|mbox)\s*\{([^{}]*)\}', r'\1', result)
    result = re.sub(r'\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}',
                    lambda m: (m.group(1) if len(m.group(1)) == 1 else f'({m.group(1)})') + '/' +
                              (m.group(2) if len(m.group(2)) == 1 else f'({m.group(2)})'), result)
    result = re.sub(r'\\sqrt\s*\{([^{}]*)\}', r'√(\1)', result)
    result = re.sub(r'\\[,;:! ]', ' ', result)
    result = re.sub(r'\\[A-Za-z]+', lambda m: LATEX_UNICODE_MAP.get(m.group(0), m.group(0)), result)

    def scripts(match):
        table = UNICODE_SUPERSCRIPTS if match.group(1) == '^' else UNICODE_SUBSCRIPTS
        content = match.group(2) if match.group(2) is not None else match.group(3)
        if all(ch in table for ch in content):
            return ''.join(table[ch] for ch in content)
        return match.group(1) + content

    result = re.sub(r'([_^])(?:\{([^{}]*)\}|(\\?\w))', scripts, result)
    return result.replace('{', '').replace('}', '').replace('\\', '')


def process_latex_in_text(text):
    """Replace every ``$...$`` in a text by its Unicode approximation.

    Parameters
    ----------
    text : str
        Text that may contain inline LaTeX between ``$`` signs.

    Returns
    -------
    str
        The text with the math converted by :func:`latex_to_unicode`.
    """
    return re.sub(r'\$(.*?)\$', lambda match: latex_to_unicode(match.group(1)), text)


def latex_to_omml_element(latex, display=False):
    """Convert LaTeX math to an equation element for a PowerPoint paragraph.

    The conversion chain is LaTeX -> MathML (latex2mathml) -> OMML (mathml2omml).
    The OMML is wrapped the way PowerPoint stores equations in text
    (``mc:AlternateContent`` with an ``a14:m`` choice and a plain-text
    fallback), and each math run gets a Cambria Math ``a:rPr``.

    Parameters
    ----------
    latex : str
        LaTeX math source without the surrounding ``$``/``$$`` delimiters.
    display : bool, optional
        If True, create a centred display equation (``m:oMathPara``);
        otherwise an inline equation (``m:oMath``). Default False.

    Returns
    -------
    lxml.etree._Element
        ``mc:AlternateContent`` element to be inserted in an ``a:p``.

    Raises
    ------
    Exception
        Any error of latex2mathml or mathml2omml for unsupported LaTeX.
    """
    source = clean_latex(latex)
    mathml = latex2mathml.converter.convert(source, display="block" if display else "inline")
    omml = mathml2omml.convert(mathml)
    omath = etree.fromstring(f'<m:wrap xmlns:m="{NS_M}">{omml}</m:wrap>')[0]

    for run in omath.iter(f'{{{NS_M}}}r'):
        rpr = etree.Element(f'{{{NS_A}}}rPr', nsmap={'a': NS_A}, lang="nl-BE")
        etree.SubElement(rpr, f'{{{NS_A}}}latin', typeface="Cambria Math")
        m_rpr = run.find(f'{{{NS_M}}}rPr')
        if m_rpr is not None:
            m_rpr.addnext(rpr)
        else:
            run.insert(0, rpr)

    alternate = etree.Element(f'{{{NS_MC}}}AlternateContent', nsmap={'mc': NS_MC})
    choice = etree.SubElement(alternate, f'{{{NS_MC}}}Choice', nsmap={'a14': NS_A14}, Requires="a14")
    a14_m = etree.SubElement(choice, f'{{{NS_A14}}}m')
    if display:
        omath_para = etree.SubElement(a14_m, f'{{{NS_M}}}oMathPara', nsmap={'m': NS_M})
        para_pr = etree.SubElement(omath_para, f'{{{NS_M}}}oMathParaPr')
        etree.SubElement(para_pr, f'{{{NS_M}}}jc').set(f'{{{NS_M}}}val', 'centerGroup')
        omath_para.append(omath)
    else:
        a14_m.append(omath)

    fallback = etree.SubElement(alternate, f'{{{NS_MC}}}Fallback')
    fallback_run = etree.SubElement(fallback, f'{{{NS_A}}}r')
    etree.SubElement(fallback_run, f'{{{NS_A}}}rPr', lang="nl-BE")
    etree.SubElement(fallback_run, f'{{{NS_A}}}t').text = latex_to_unicode(source)
    return alternate


def contains_equation(shape):
    """Tell whether a shape contains a native PowerPoint equation.

    Parameters
    ----------
    shape : power_pptx.shapes.base.BaseShape
        Shape to inspect.

    Returns
    -------
    bool
        True if the shape XML contains an ``a14:m`` equation element.
    """
    return next(shape.element.iter(f'{{{NS_A14}}}m'), None) is not None


def add_math(paragraph, latex, display=False):
    """Append an equation to a paragraph, falling back to Unicode text.

    Parameters
    ----------
    paragraph : power_pptx.text.text._Paragraph
        Paragraph to which the equation is appended.
    latex : str
        LaTeX math source without the surrounding ``$``/``$$`` delimiters.
    display : bool, optional
        If True, add a centred display equation. Default False.
    """
    try:
        element = latex_to_omml_element(latex, display=display)
    except Exception as e:
        print(f"   latex2mathml/mathml2omml failed for '{latex[:60]}': {e}")
        paragraph.add_run().text = latex_to_unicode(latex)
        return
    end_para_rpr = paragraph._p.find(f'{{{NS_A}}}endParaRPr')
    if end_para_rpr is not None:
        end_para_rpr.addprevious(element)
    else:
        paragraph._p.append(element)


def parse_markdown_bullets(md_text):
    """Split markdown text into (level, text) items for slide paragraphs.

    Display equations (``$$...$$`` and equation-like environments, possibly
    spanning several lines) are first collapsed into a single ``$$...$$``
    item. Headings (``# ...``) become bold level-0 paragraphs.

    Parameters
    ----------
    md_text : str
        Markdown source of a cell.

    Returns
    -------
    list[tuple[int, str]]
        Paragraph items: level 0 for plain text, 1.. for bullet nesting levels.
    """
    def collapse(match):
        body = match.group('dollar') if match.group('dollar') is not None else match.group('body')
        return '\n$$' + clean_latex(body) + '$$\n'

    md_text = DISPLAY_MATH_PATTERN.sub(collapse, md_text.strip())
    md_text = re.sub(r'\n{3,}', '\n\n', md_text).strip()
    bullets = []
    for line in md_text.split('\n'):
        bullet = re.match(r'^(\s*)[-*+]\s+(.*)$', line)
        heading = re.match(r'^\s*#+\s+(.*)$', line)
        if bullet:
            level = len(bullet.group(1).expandtabs(4)) // 2  # 2 spaces per indent
            bullets.append((level + 1, bullet.group(2).strip()))
        elif heading:
            bullets.append((0, f'**{heading.group(1).strip()}**'))
        else:
            bullets.append((0, line))
    return bullets


def add_parsed_bullet(paragraph, text):
    """Fill a paragraph with markdown text, including bold, HTML sub/sup and math.

    Parameters
    ----------
    paragraph : power_pptx.text.text._Paragraph
        Empty paragraph to fill.
    text : str
        One line of markdown. Supported markup: ``**bold**``,
        ``<sub>..</sub>``, ``<sup>..</sup>``, inline math ``$...$`` and display
        math ``$$...$$`` (both converted to native PowerPoint equations).
    """
    pattern = (
        r"(?P<display>\$\$(?P<d>.+?)\$\$)|"
        r"(?P<sub><sub>(?P<subt>.*?)</sub>)|"
        r"(?P<sup><sup>(?P<supt>.*?)</sup>)|"
        r"(?P<bold>\*\*(?P<b>.+?)\*\*)|"
        r"(?P<math>(?<!\\)\$(?P<m>[^$]+?)(?<!\\)\$)"
    )

    def add_text(value, **font):
        if not value:
            return
        run = paragraph.add_run()
        run.text = value.replace(r'\$', '$')
        if font.get('bold'):
            run.font.bold = True
        if font.get('baseline'):
            run.font.size = Pt(18)
            run.font._element.set('baseline', font['baseline'])

    last_end = 0
    for match in re.finditer(pattern, text):
        add_text(text[last_end:match.start()])
        if match.group("display"):
            add_math(paragraph, match.group("d"), display=text.strip() == match.group(0))
        elif match.group("sub"):
            add_text(match.group("subt"), baseline='-25000')
        elif match.group("sup"):
            add_text(match.group("supt"), baseline='45000')
        elif match.group("bold"):
            add_text(match.group("b"), bold=True)
        elif match.group("math"):
            add_math(paragraph, match.group("m"))
        last_end = match.end()
    add_text(text[last_end:])


for ipath in notebooks:
    print("file om te zetten: ",ipath)
    ntbk = nbf.read(ipath, nbf.NO_CONVERT)
    idcounter=0
    prs = Presentation(slidetemplate)
    slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_title])
    footer = ntbk.metadata.get('KULeuvenSlides', {}).get('title', '').replace('<BR>', '\n')
    if "title" in ntbk.metadata.get('KULeuvenSlides', {}):
        title_shape = slide.shapes.title
        title_shape.text = ntbk.metadata.KULeuvenSlides["title"].replace("<BR>","\n")
        #title_shape.text_frame.fit_text()
        #title_shape.text_frame.paragraphs[0].font.size = Pt(44)
        #title_shape.text_frame.paragraphs[0].font.bold = True
        #title_shape.text_frame.paragraphs[0].font.color.rgb = RGBColor(255, 255, 255)  # White text
        #title_shape.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
    if "subtitle" in ntbk.metadata.get('KULeuvenSlides', {}):
        subtitle= slide.shapes.add_textbox(Inches(7),Inches(4.5), Inches(5),Inches(2.0))  #left, top, width, height
        subtitle.text = ntbk.metadata.KULeuvenSlides["subtitle"].replace("<BR>","\n")
        #subtitle.text_frame.fit_text()
        for par in subtitle.text_frame.paragraphs:
            par.font.size = Pt(24)
            par.font.color.rgb = (RGBColor(255, 255, 255))  # White text
        #subtitle.text_frame.paragraphs[0].alignment = (PP_ALIGN.CENTER)
    if "authors" in ntbk.metadata.get('KULeuvenSlides', {}):
        txBox = slide.shapes.add_textbox(Inches(7),Inches(6.1), Inches(2),Inches(0.5))  #left, top, width, height
        tf = txBox.text_frame
        tf.text = ntbk.metadata.KULeuvenSlides["authors"]
        #tf.paragraphs[0].font.size = Pt(24)
        tf.paragraphs[0].font.color.rgb = RGBColor(255, 255, 255)
        #tf.paragraphs[0].alignment = PP_ALIGN.CENTER        
    if "date" in ntbk.metadata.get('KULeuvenSlides', {}):
        txBox = slide.shapes.add_textbox(Inches(7),Inches(6.3), Inches(2),Inches(0.5))  #left, top, width, height
        tf = txBox.text_frame
        tf.text = ntbk.metadata.KULeuvenSlides["date"]
        #tf.paragraphs[0].font.size = Pt(24)
        tf.paragraphs[0].font.color.rgb = RGBColor(255, 255, 255)
        #tf.paragraphs[0].alignment = PP_ALIGN.CENTER
    
    for index,cell in enumerate(ntbk.cells):
        if "code" in cell.get('cell_type', {}) and not("remove_cell4pptx" in cell.metadata.get('tags', {})):
            if "slide_type" in cell.metadata.get('slideshow', {}):
                if  cell.metadata.slideshow.get("slide_type", ())=="slide":
                   for output_idx, output in enumerate(cell.get("outputs", ())):
                        imageformat=None
                        for imageformat_test in ["image/gif", "image/jpeg", "image/png"]:
                            if imageformat_test in output.get("data", {}):
                                imageformat=imageformat_test
                        if imageformat:                           
                            slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_fig])
                            maketitle(cell,slide)
                            vertical_shift,horizontal_shift,scaling_factor=Inches(0),Inches(0),1.0
                            if "KULeuvenSlides" in cell.get('metadata', {}):
                                if "eq_vertical" in cell.metadata.get('KULeuvenSlides', {}):
                                    if cell.metadata.KULeuvenSlides["eq_vertical"]:
                                        vertical_shift=Inches(cell.metadata.KULeuvenSlides["eq_vertical"])
                                if "eq_horizontal" in cell.metadata.get('KULeuvenSlides', {}):
                                    if cell.metadata.KULeuvenSlides["eq_horizontal"]:
                                        horizontal_shift=Inches(cell.metadata.KULeuvenSlides["eq_horizontal"])
                                if "eq_scale" in cell.metadata.get('KULeuvenSlides', {}):
                                    if cell.metadata.KULeuvenSlides["eq_scale"]:
                                        scaling_factor=cell.metadata.KULeuvenSlides["eq_scale"]
                            image_stream = io.BytesIO(base64.b64decode(output.data[imageformat]))
                            try:                            
                                pictp=slide.shapes.add_picture(image_stream, body_left, body_top, height=body_height) 
                                if pictp.width>prs.slide_width:
                                    factorsc=(body_height*prs.slide_width)//pictp.width
                                    pictp.width=int(prs.slide_width*scaling_factor)
                                    pictp.height= int(factorsc*scaling_factor)
                                    pictp.left=horizontal_shift
                                    pictp.top=body_top+vertical_shift    
                                else:
                                    pictp.left=(prs.slide_width-pictp.width)//2+horizontal_shift
                                    pictp.top=body_top+vertical_shift
                                    pictp.height= int(body_height*scaling_factor)
                                    pictp.width=int(pictp.width*scaling_factor)
                                running_height=body_top+pictp.height+Inches(0.1)
                            except UnidentifiedImageError:
                                print("  "+imageformat+"  error for cell number "+str(index))
                                running_height=body_top
                        elif "".join(cell.source).startswith("display.Video("):
                            # Extract video path from Video() call
                            video_path = None
                            source_line = cell.source.strip()
                            # print(source_line)
                            # Look for Video("path") pattern
                            import re
                            video_match = re.search(r'display.Video\s*\(\s*["\']([^"\']+)["\']', source_line)
                            if video_match:
                                video_path = ipath.split('/')[0] + '/' + video_match.group(1)[2:]
                                print(f"  Found Video call with path: {video_path}")
                                
                                slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_fig])
                                maketitle(cell,slide)  
                                try:                            
                                    film=slide.shapes.add_movie(video_path, body_left, body_top,
                                                                 height=body_height,width=body_width,poster_frame_image=video_path+'.jpeg', mime_type='video/mp4')
                                    if film.width>prs.slide_width:
                                        film.width=prs.slide_width
                                        film.left=Inches(0)
                                    else:
                                        film.left=(prs.slide_width-film.width)//2
                                    running_height=body_top+film.height+Inches(0.1)
                                except UnidentifiedImageError:
                                    print("  video/mp4  error for cell number "+str(index))
                                    running_height=body_top
                                running_height = body_top + Inches(4)
                            else:
                                print(f"  Could not extract path from Video call in cell {index}")
                                running_height = body_top
                        
                        # elif "text/html" in output.get("data", {}):  # er zitten veel header lines voor de html
                            # lines="".join(output.data["text/html"]).split('\n')
                            # for isl in range(0,len(lines),lines_per_chunk):
                                # slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_code])
                                # maketitle(cell,slide)
                                # for isp in range(isl,min(isl+lines_per_chunk,len(lines))):
                                    # soup = BeautifulSoup(lines[isp]), "html.parser") ##. dit moet niet per lijn maar op het geheel
                                    # p=slide.shapes[0].text_frame.paragraphs[isp-isl] 
                                    # for span in soup.find_all("span"):
                                        # style = span.get("style", "")
                                        # color_match = re.search(r"color:\s*(#[0-9a-fA-F]{6})", style)
                                        # color = RGBColor(255, 255, 255)  # default white
                                        # if color_match:
                                            # hex_color = color_match.group(1)
                                            # color = RGBColor(*(int(hex_color[i:i+2], 16) for i in (1, 3, 5)))
                                        # run = p.add_run()
                                        # run.text = span.text
                                        # run.font.color.rgb = color
                                        # run.font.name = 'Courier New'   
                                        # run.font.size = Pt(14)
                        elif "text/plain" in output.get("data", {}):
                            lines="".join(output.data["text/plain"]).split('\n')
                            for i in range(0,len(lines),lines_per_chunk):
                                slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_code])
                                maketitle(cell,slide) 
                                slide.shapes[0].text="\n".join(lines[i:i+lines_per_chunk])
                                for par in slide.shapes[0].text_frame.paragraphs:
                                    par.font.color.rgb = RGBColor(255, 255, 255)
                                # relative line spacing: a fixed Pt() spacing cannot shrink with the font, so fit_text (power-pptx>=2.15) fails
                                slide.shapes[0].text_frame.fit_text(font_family="Courier",max_size=24, font_file=r".github/common/fonts/cour.ttf", line_spacing=1.0)
                                running_height=body_top+slide.shapes[0].height+Inches(0.3)
                        elif "text" in output:
                            lines="".join(output["text"]).split('\n')
                            for i in range(0,len(lines),lines_per_chunk):
                                slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_text])
                                maketitle(cell,slide) 
                                slide.shapes[0].text="\n".join(lines[i:i+lines_per_chunk])
                                for par in slide.shapes[0].text_frame.paragraphs:
                                    par.font.color.rgb = RGBColor(0,0,0)
                                slide.shapes[0].text_frame.fit_text(font_family="Courier",max_size=24, font_file=r".github/common/fonts/cour.ttf", line_spacing=1.0)
                                running_height=body_top+slide.shapes[0].height+Inches(0.3)         
                        else:
                            print(f"  content_type error for cell number {index}")
                            print(f"    Available output data types: {list(output.get('data', {}).keys())}")
                            print(f"    Available cell.outputs keys: {list(cell.outputs[output_idx].keys()) if hasattr(cell, 'outputs') and output_idx < len(cell.outputs) else 'N/A'}")
                            print(f"    All cell.outputs structure: {[list(out.keys()) for out in cell.outputs] if hasattr(cell, 'outputs') else 'No outputs'}")
                            
        if "markdown" in cell.get('cell_type', {}) and not("remove_cell4pptx" in cell.metadata.get('tags', {})):
            if "slide_type" in cell.metadata.get('slideshow', {}):
                md_text="".join(cell.get('source', {}))
                bullets = parse_markdown_bullets(md_text)
                if cell.metadata.slideshow.slide_type == "slide":
                    if ("KULeuvenSlides" in cell.get('metadata', {}) and "slide_code" in cell.metadata.get('KULeuvenSlides', {}) and cell.metadata.KULeuvenSlides.slide_code == "title"):
                        slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_subtitle])
                        maketitle(cell,slide)
                        running_height=body_top
                    else:
                        slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_mdtext])
                        maketitle(cell,slide)
                        body_shape = slide.shapes[0]
                        tf = body_shape.text_frame
                        tf.clear()  # Remove any existing paragraphs
                        tf.text = ""  # Clear existing text
                        for idx, (level, text) in enumerate(bullets):
                            if idx == 0:
                                # Reuse the existing paragraph for the first bullet
                                p = tf.paragraphs[0]
                            else:
                                p = tf.add_paragraph()
                            p.level = level
                            add_parsed_bullet(p, text)
                        tf.auto_size = MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
                        running_height = body_top+body_shape.height + Inches(0.2)
                    
                elif cell.metadata.slideshow.get("slide_type", ())=="notes":
                    if slide is not None:  # Notes require a previous slide to exist
                        notes_slide = slide.notes_slide
                        notes_slide.notes_text_frame.text = md_text

                # Process slide content for slide and fragment types
                horizontal_shift=Inches(0)
                scaling_factor=1.0
                if slide is not None and cell.metadata.slideshow.get("slide_type", ())=="fragment": 
                    if "KULeuvenSlides" in cell.get('metadata', {}):
                        if "eq_vertical" in cell.metadata.get('KULeuvenSlides', {}):
                            if cell.metadata.KULeuvenSlides["eq_vertical"]:
                                running_height+=Inches(cell.metadata.KULeuvenSlides["eq_vertical"])
                        if "eq_horizontal" in cell.metadata.get('KULeuvenSlides', {}):
                            if cell.metadata.KULeuvenSlides["eq_horizontal"]:
                                horizontal_shift=Inches(cell.metadata.KULeuvenSlides["eq_horizontal"])
                        if "eq_scale" in cell.metadata.get('KULeuvenSlides', {}):
                            if cell.metadata.KULeuvenSlides["eq_scale"]:
                                scaling_factor=cell.metadata.KULeuvenSlides["eq_scale"]
                                
                    display_equations = list(DISPLAY_MATH_PATTERN.finditer(md_text))
                    other_text = DISPLAY_MATH_PATTERN.sub('', md_text).strip()
                    pictp = None
                    if DISPLAY_MATH_AS_PNG and len(display_equations) == 1 and not other_text:
                        equation = display_equations[0]
                        if equation.group('dollar') is not None:
                            latexpng = '$$' + clean_latex(equation.group('dollar')) + '$$'
                        else:
                            latexpng = (r'\begin{' + equation.group('env') + '}' + clean_latex(equation.group('body'))
                                        + r'\end{' + equation.group('env') + '}')
                        try:
                            pictp=slide.shapes.add_picture(io.BytesIO(latex_to_png(latexpng,backend="dvipng",scale=2*scaling_factor)), Inches(1),running_height) 
                        except UnidentifiedImageError:
                            print("   latex error for cell number "+str(index)+", using an editable equation instead")
                        except Exception as e:
                            print(f"   latex error for cell number {index}: {e}, using an editable equation instead")
                        if pictp is not None:
                            if pictp.width>prs.slide_width:
                                factorsc=(body_height*prs.slide_width)//pictp.width
                                pictp.width=prs.slide_width
                                pictp.height= factorsc
                                pictp.left=horizontal_shift
                            else:
                                pictp.left=horizontal_shift+(prs.slide_width-pictp.width)//2
                            running_height+=pictp.height+Inches(0.3)
                    if pictp is None:
                        body_shape = clone_shape(slide.shapes[0],  top=running_height, idcounter=idcounter)
                        idcounter+=1
                        tf = body_shape.text_frame
                        tf.clear()  # Remove any existing paragraphs
                        tf.text = ""  # Clear existing text
                        for idx, (level, text) in enumerate(bullets):
                            if idx == 0:
                                # Reuse the existing paragraph for the first bullet
                                p = tf.paragraphs[0] if tf.paragraphs else tf.add_paragraph()
                            else:
                                p = tf.add_paragraph()
                            p.level = level
                            add_parsed_bullet(p, text)
                        tf.auto_size = MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
                        body_shape.height=int(body_shape.height*scaling_factor)
                        running_height += body_shape.height + Inches(0.2)
                        body_shape.left += horizontal_shift

                                   

    slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_statement])
    slide = prs.slides.add_slide(prs.slide_layouts[KUL_layout_end])

    for slide in prs.slides:
        for shape in list(slide.placeholders):
            if (shape.placeholder_format.type in (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT)
                    and isinstance(shape, Shape) and not shape.text_frame.text.strip()
                    and not contains_equation(shape)):
                shape.element.getparent().remove(shape.element)

    slide_height = prs.slide_height
    assert slide_height is not None
    for number, slide in enumerate(prs.slides, start=1):
        if number == 1:
            continue

        for placeholder in slide.slide_layout.placeholders:
            placeholder_type = placeholder.placeholder_format.type
            if placeholder_type not in (PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER):
                continue
            left, top, width, height = placeholder.left, placeholder.top, placeholder.width, placeholder.height
            if left is None or top is None or width is None or height is None:
                continue
            if top < slide_height * 0.9:
                continue

            existing = next(
                (shape for shape in slide.placeholders
                 if shape.placeholder_format.idx == placeholder.placeholder_format.idx),
                None,
            )
            occupied = any(
                (existing is None or shape.element is not existing.element)
                and shape.left < left + width
                and shape.left + shape.width > left
                and shape.top < top + height
                and shape.top + shape.height > top
                for shape in slide.shapes
            )
            if occupied:
                continue
            if existing is None:
                slide.shapes.clone_placeholder(placeholder)
                existing = slide.placeholders[placeholder.placeholder_format.idx]
            if isinstance(existing, Shape):
                existing.text = footer if placeholder_type == PP_PLACEHOLDER.FOOTER else str(number)

    prs.save(ipath[:-6]+".pptx")