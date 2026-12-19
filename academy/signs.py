"""Study illustrations based on the Delhi Traffic Police road signs chart."""
from typing import NamedTuple


class Sign(NamedTuple):
    code: str
    name: str
    description: str
    action: str


GROUPS = {
    "Mandatory": (
        Sign("stop", "Stop", "Red octagon with STOP in white", "Stop completely at the line. Check for traffic before moving."),
        Sign("yield", "Give way", "Inverted white triangle with a red border", "Slow down and let traffic on the priority road pass. Stop if needed."),
        Sign("entry", "No entry", "Red disc with a white horizontal bar", "Do not enter from this direction."),
        Sign("speed", "Speed limit", "Red ring enclosing the number 40", "Stay at or below 40 km/h. Slow down further if conditions require it."),
        Sign("pass", "Overtaking prohibited", "Red ring around a black car and a red car side by side", "Stay behind the vehicle ahead. Do not pass it here."),
        Sign("horn", "Horn prohibited", "Red diagonal across a black horn", "Do not sound your horn in this zone."),
        Sign("park", "No parking", "Blue disc with one red diagonal", "Do not park along the restricted stretch."),
        Sign("halt", "No stopping", "Blue disc with a red cross", "Do not stop here, even for a brief pickup."),
        Sign("left", "Keep left", "Blue disc with an arrow pointing down and left", "Pass to the left of the traffic island or obstruction."),
    ),
    "Cautionary": (
        Sign("crossing", "Pedestrian crossing", "Red triangle with a person walking on stripes", "Slow down and be ready to stop for people crossing."),
        Sign("curve", "Right-hand curve", "Red triangle containing an arrow bending right", "Reduce speed before entering the right bend."),
        Sign("bridge", "Narrow bridge", "Red triangle with two lines pinching inward", "Slow down and check for approaching vehicles before entering."),
        Sign("hump", "Speed hump", "Red triangle containing a raised mound", "Slow down before reaching the hump."),
        Sign("junction", "Crossroad", "Red triangle containing a black cross", "Check for traffic joining from either side."),
        Sign("signal", "Traffic signals ahead", "Red triangle with red, amber and green lights", "Look for the signals and prepare to stop."),
    ),
    "Informatory": (
        Sign("hospital", "Hospital", "White H on a blue square", "A hospital is nearby. Avoid unnecessary noise."),
        Sign("parking", "Parking", "White P on a blue square", "Look for marked parking spaces and check local restrictions."),
        Sign("deadend", "No through road", "Blue square with a white stem and red horizontal cap", "The road ends ahead. Choose another route for through travel."),
    ),
}
SIGNS = {s.code: s for group in GROUPS.values() for s in group}


PREVIEWS = (SIGNS["stop"], SIGNS["crossing"], SIGNS["left"])


class Question(NamedTuple):
    sign: Sign
    prompt: str
    choices: tuple[str, str, str]
    key: int


QUESTIONS = (
    Question(SIGNS["stop"], "What must you do before proceeding?", ("Slow down only", "Come to a full stop", "Sound the horn"), 1),
    Question(SIGNS["crossing"], "What should you watch for ahead?", ("Pedestrians crossing", "A cycle track ending", "A railway crossing"), 0),
    Question(SIGNS["speed"], "What does the number tell you?", ("Minimum speed", "Distance to the next town", "Maximum speed of 40 km/h"), 2),
    Question(SIGNS["pass"], "Which action is prohibited here?", ("Keeping left", "Overtaking another vehicle", "Entering the road"), 1),
    Question(SIGNS["horn"], "Which instruction applies?", ("Do not sound the horn", "Sound the horn before passing", "Stop at a hospital"), 0),
    Question(SIGNS["yield"], "How should you approach this junction?", ("Accelerate through", "Assume you have priority", "Slow down and yield to traffic on the priority road"), 2),
)
