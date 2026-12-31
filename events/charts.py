"""Charts on the survey dashboard: each line is one question, and each point one finished event's average answer, over the
last year, on the 0 (worst) to 4 (best) scale."""
from django.utils.html import format_html
from jchart import Chart
from jchart.config import Axes, DataSet

from events.models import SurveyQuestion

#: The lines' colors, in the questions' order, the first six of ``analytics.charts.COLORS``: blue, orange, green, red,
#: teal and yellow, as finance's charts start, and never purple, which is Projection's.
COLORS = ((78, 121, 167), (242, 142, 43), (89, 161, 79), (225, 87, 89), (118, 183, 178), (237, 201, 72))


#: Each line's points have a shape too, so no line is told from another by its color alone (``SHAPES`` in analytics.js).
SHAPES = ('circle', 'triangle', 'rect', 'rectRot', 'star', 'cross', 'crossRot')


class SurveyChart(Chart):
    """The questions behind one of the dashboard's four scores. It fills the box it is put in (``lnl-chart``)."""
    chart_type = 'line'
    animation = {'duration': 0}
    legend = {'position': 'bottom', 'labels': {'usePointStyle': True}}
    scales = {
        'xAxes': [Axes(type='time', position='bottom')],
        'yAxes': [Axes(ticks={'min': 0, 'max': 4})],
    }

    def __init__(self, area, events, ratings, questions=None):
        """``events`` are the year's events with answers and ``ratings`` is ``events.surveys.ratings`` for them.
        ``questions`` are every survey question, from a page that draws several of these and has read them once."""
        super().__init__()
        self.options = {'maintainAspectRatio': False}
        self.area, self.events, self.ratings, self.questions = area, events, ratings, questions

    def render_html(self, context):
        """The canvas alone: jchart's own is in a box with no height, and has no name for a screen reader."""
        return format_html('<canvas id="{}" role="img" aria-label="{}: each question\'s average score over the past year"></canvas>',
                           context['html_id'], SurveyQuestion.Area(self.area).label)

    def get_datasets(self, *args, **kwargs):
        from events.surveys import average

        lines = []
        questions = SurveyQuestion.objects.filter(area=self.area) if self.questions is None else self.questions
        asked = [question for question in questions if question.area == self.area and question.is_rating]
        for index, question in enumerate(asked):
            points = [{'x': event.datetime_start.isoformat(), 'y': average(self.ratings[event.pk][question])}
                      for event in self.events if self.ratings.get(event.pk, {}).get(question)]
            if points or question.active:
                line = DataSet(label=question.short_label, data=points, type='line', fill=False, lineTension=0, pointRadius=4,
                               pointStyle=SHAPES[index % len(SHAPES)], color=COLORS[index % len(COLORS)])
                line['borderColor'] = line['pointBorderColor']  # jchart makes the line half see-through
                lines.append(line)
        return lines
