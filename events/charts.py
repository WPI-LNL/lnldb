"""Charts on the survey dashboard: each line is one question, and each point one finished event's average answer, over the
last year, on the 0 (worst) to 4 (best) scale."""
from jchart import Chart
from jchart.config import Axes, DataSet

from events.models import SurveyQuestion

#: The lines' colors, in the questions' order, the first six of ``analytics.charts.COLORS``: the four that stand out on
#: a light page and a dark one come first, and never purple, which is Projection's.
COLORS = ((78, 121, 167), (156, 117, 95), (225, 87, 89), (89, 161, 79), (242, 142, 43), (118, 183, 178))


class SurveyChart(Chart):
    """The questions behind one of the dashboard's four scores."""
    chart_type = 'line'
    scales = {
        'xAxes': [Axes(type='time', position='bottom')],
        'yAxes': [Axes(ticks={'min': 0, 'max': 4})],
    }

    def __init__(self, area, events, ratings, questions=None):
        """``events`` are the year's events with answers and ``ratings`` is ``events.surveys.ratings`` for them.
        ``questions`` are every survey question, from a page that draws several of these and has read them once."""
        super().__init__()
        self.area, self.events, self.ratings, self.questions = area, events, ratings, questions

    def get_datasets(self, *args, **kwargs):
        from events.surveys import average

        lines = []
        questions = SurveyQuestion.objects.filter(area=self.area) if self.questions is None else self.questions
        asked = [question for question in questions if question.area == self.area and question.is_rating]
        for index, question in enumerate(asked):
            points = [{'x': event.datetime_start.isoformat(), 'y': average(self.ratings[event.pk][question])}
                      for event in self.events if self.ratings.get(event.pk, {}).get(question)]
            if points or question.active:
                line = DataSet(label=question.short_label, data=points, type='line', fill=False, lineTension=0,
                               color=COLORS[index % len(COLORS)])
                line['borderColor'] = line['pointBorderColor']  # jchart makes the line half see-through
                lines.append(line)
        return lines
