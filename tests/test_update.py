import unittest
from bs4 import BeautifulSoup
from scripts.update import parse_train, station_pages, calendars

BASE='https://timetables.jreast.co.jp/2612/train/1/1.html'
HTML='<h1>のぞみ 123号</h1><table><caption>2026年12月</caption><tr>'+''.join('<th>'+d+'</th>' for d in '日月火水木金土')+'</tr><tr><td>1</td><td><b>2</b></td><td>3</td></tr></table><table><tr><th>新横浜</th><td>15:07着 15:08発</td></tr></table>'
class ParserTest(unittest.TestCase):
    def test_direction(self):
        s=BeautifulSoup(HTML,'html.parser')
        self.assertEqual(parse_train(s,BASE,'up')[0]['stationTime'],'15:07')
        self.assertEqual(parse_train(s,BASE,'down')[0]['stationTime'],'15:08')
        self.assertEqual(parse_train(s,BASE,'down')[0]['dates'],['2026-12-02'])
    def test_missing_calendar(self):
        with self.assertRaises(ValueError): calendars(BeautifulSoup('<p>no calendar</p>','html.parser'),BASE)
    def test_station(self):
        s=BeautifulSoup(''.join('<a href="/2612/timetable/tt0888/08880'+d+w+'.html">link</a>' for d in '12' for w in '01'),'html.parser')
        self.assertEqual(len(station_pages(s)),4)
if __name__=='__main__': unittest.main()
