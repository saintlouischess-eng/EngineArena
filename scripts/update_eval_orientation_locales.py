"""Offline translations for evaluation score text orientation."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
codes = ('en','es','fr','de','pt','it','nl','pl')
messages = {
    'Score text orientation': ['Orientación del texto de evaluación','Orientation du texte du score','Ausrichtung des Bewertungstexts','Orientação do texto da avaliação','Orientamento del testo della valutazione','Richting van de evaluatietekst','Orientacja tekstu oceny'],
    'Vertical (up and down)': ['Vertical (de arriba abajo)','Verticale (de haut en bas)','Vertikal (von oben nach unten)','Vertical (de cima para baixo)','Verticale (dall’alto in basso)','Verticaal (van boven naar beneden)','Pionowo (z góry na dół)'],
    'Horizontal (left to right)': ['Horizontal (de izquierda a derecha)','Horizontale (de gauche à droite)','Horizontal (von links nach rechts)','Horizontal (da esquerda para a direita)','Orizzontale (da sinistra a destra)','Horizontaal (van links naar rechts)','Poziomo (od lewej do prawej)'],
    'Choose vertical or horizontal score text inside the bar. Horizontal text fits the bar width; widen the bar for larger numbers. This applies to focused and live game boards.': [
        'Elige texto de evaluación vertical u horizontal dentro de la barra. El texto horizontal se ajusta al ancho; ensancha la barra para números más grandes. Se aplica al tablero enfocado y a los tableros en directo.',
        'Choisissez un texte vertical ou horizontal dans la barre. Le texte horizontal s’adapte à sa largeur ; élargissez la barre pour agrandir les chiffres. Ce réglage s’applique à la partie suivie et aux échiquiers en direct.',
        'Wählen Sie vertikalen oder horizontalen Bewertungstext im Balken. Horizontaler Text passt sich der Breite an; verbreitern Sie den Balken für größere Zahlen. Dies gilt für die fokussierte Partie und die Live-Bretter.',
        'Escolha texto de avaliação vertical ou horizontal na barra. O texto horizontal adapta-se à largura; alargue a barra para números maiores. Aplica-se ao tabuleiro em foco e aos tabuleiros ao vivo.',
        'Scegli il testo della valutazione verticale o orizzontale nella barra. Il testo orizzontale si adatta alla larghezza; allarga la barra per numeri più grandi. Vale per la partita in primo piano e i tabelloni in diretta.',
        'Kies verticale of horizontale evaluatietekst in de balk. Horizontale tekst past zich aan de breedte aan; maak de balk breder voor grotere cijfers. Dit geldt voor het gevolgde bord en de liveborden.',
        'Wybierz pionowy lub poziomy tekst oceny wewnątrz paska. Tekst poziomy dopasowuje się do szerokości; poszerz pasek, aby powiększyć cyfry. Dotyczy to głównej partii i szachownic na żywo.'
    ]
}
sources_path = ROOT/'locales/sources.json'
sources = json.loads(sources_path.read_text(encoding='utf-8'))
for key in messages: sources[key] = ['ui/evaluation-ui.js']
sources_path.write_text(json.dumps(sources,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
for index,code in enumerate(codes):
    path = ROOT/'locales'/f'{code}.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    for key,translations in messages.items(): data['messages'][key] = key if index == 0 else translations[index-1]
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
