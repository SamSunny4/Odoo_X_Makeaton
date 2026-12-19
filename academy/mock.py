"""Public LL sampler and enrolled students' revision guide."""

from dataclasses import dataclass

from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core.models import Learner
from core.roles import role_of

BANK = "https://transport.maharashtra.gov.in/Site/Upload/Pdf/Question-Bank-English.pdf"


@dataclass(frozen=True)
class Question:
    number: int
    topic: str
    prompt: str
    options: tuple[str, str, str]
    key: int
    explanation: str
    drill: str
    solution: str
    related: int


# Source IDs refer to the Maharashtra MVD English bank. Choices are reordered.
QUESTIONS = (
    Question(142, "Hill priority",
        "Two cars meet on a steep, narrow ghat road. Only one can pass. Which driver gets priority?",
        ("The driver descending the slope", "The driver climbing the slope", "The driver with the heavier load"), 1,
        "Give the uphill vehicle room to continue. Stopping and restarting on a steep climb can cause it to roll back. The heavier vehicle has no special priority here.",
        "A narrow bridge has room for one vehicle. A driver at the opposite end is about to enter. What should you do?",
        "Wait until the other vehicle has cleared the bridge before crossing.", 3),
    Question(312, "Road markings",
        "Two unbroken yellow lines run along the edge of the road. What restriction do they indicate?",
        ("No overtaking in either direction", "No parking, but a brief pickup is allowed", "No stopping or parking"), 2,
        "Check the position of the marking first. These lines run along the kerb. Even stopping briefly to pick up a passenger is prohibited here.",
        "How does the restriction change with just one continuous yellow line at the road edge?",
        "A single line marks a parking restriction. Always check accompanying signs.", 311),
    Question(369, "Overtaking",
        "You have started passing a car when its right indicator comes on. What is your next move?",
        ("Abandon the pass, check your mirrors and return left when safe",
         "Hold your position alongside until the driver commits to the turn",
         "Flash your lights and complete the pass before the car turns"), 0,
        "The other car may move across your path. Stop trying to pass. Check the space behind you before returning left so you do not cut off another driver.",
        "What should scanning include beyond watching the lane directly ahead?",
        "Keep checking the sides of the road and your mirrors as well as the road ahead.", 367),
    Question(210, "Downhill braking",
        "In a manual car descending a slope, which pedal should you press first when slowing down?",
        ("Clutch first, then the brake", "Brake first, then the clutch if needed", "Both pedals together from the outset"), 1,
        "Pressing the clutch too early disconnects the engine from the wheels. Brake with the transmission engaged and use the clutch when a gear change or stop requires it.",
        "Which gear helps control speed on a long descent?",
        "Select a suitable lower gear so engine braking helps control the descent.", 184),
    Question(310, "Clutch control",
        "What does a driving instructor mean by riding the clutch?",
        ("Making frequent, complete gear changes", "Driving in gear with the clutch fully released",
         "Keeping the pedal partly depressed while driving"), 2,
        "Holding the pedal partway down lets the clutch slip. Once the car is moving and a gear change is complete, take your foot off the pedal.",
        "How does a driver use engine braking in a manual vehicle?",
        "Shift down progressively to suitable gears with the engine running.", 211),
    Question(194, "Visibility",
        "On a foggy road, why can switching to high beam make it harder to see?",
        ("Fog scatters light back towards you, creating glare",
         "The stronger beam makes the fog transparent but hides road markings",
         "The extra light only affects drivers approaching from the opposite direction"), 0,
        "Suspended droplets scatter light back into your eyes. The bright veil reduces contrast, so obstacles may be harder to distinguish. Use dipped headlights.",
        "In heavy rain, a layer of water separates the tyres from the road and the car begins to slide. What is this called?",
        "Aquaplaning. Water between the tyres and the road reduces grip.", 370),
)


def access(request):
    person = None
    if role_of(request.user) == "learner":
        person = Learner.objects.filter(user=request.user).first()
    return {
        "person": person,
        "enrolled": bool(
            person
            and person.stage == Learner.Stage.ENROLLED
            and person.course_exit != Learner.Exit.WITHDRAWN
        ),
    }


@never_cache
@require_http_methods(["GET", "POST"])
def mock_test(request):
    context = dict(access(request), bank=BANK, total=len(QUESTIONS))
    answers = []
    fields = []
    for i, question in enumerate(QUESTIONS):
        name = f"q{i}"
        raw = request.POST.getlist(name)
        answer = int(raw[0]) if len(raw) == 1 and raw[0] in ("0", "1", "2") else None
        answers.append(answer)
        fields.append(dict(name=name, prompt=question.prompt, options=question.options, selected=answer))
    if request.method == "POST" and None not in answers:
        review = [dict(number=q.number, topic=q.topic, correct=a == q.key,
                       chosen=q.options[a], answer=q.options[q.key])
                  for q, a in zip(QUESTIONS, answers)]
        context.update(review=review, score=sum(r["correct"] for r in review))
    else:
        context.update(fields=fields, incomplete=request.method == "POST")
    return render(request, "academy/mock.html", context, status=400 if context.get("incomplete") else 200)


@never_cache
@require_safe
def guide(request):
    context = access(request)
    if not context["enrolled"]:
        return redirect("mock_test")
    return render(request, "academy/guide.html", dict(context, questions=QUESTIONS, bank=BANK))
