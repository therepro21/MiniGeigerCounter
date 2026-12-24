import os
import tempfile
import unittest
from unittest.mock import patch


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.dict(os.environ, MINIGEIGER_DATA=temp.name):
            import app
        self.app = app
        paths = patch.multiple(app, DATA=app.Path(temp.name),
            DB_FILE=app.Path(temp.name)/'test.sqlite',
            CONFIG_FILE=app.Path(temp.name)/'config.json')
        paths.start()
        self.addCleanup(paths.stop)
        monitor = patch.object(app,'monitor',app.Monitor())
        self.m = monitor.start()
        self.addCleanup(monitor.stop)

    async def test_window_and_reset(self):
        self.m.started_at=100
        for t in (140,141,199.5):
            self.m._register_pulse(t,self.m.cfg)
        with patch('time.time',return_value=200):
            s=self.m.state()
            self.assertEqual((s['current_cps'],s['cpm'],len(self.m.pulses)),(1,2,1))
            await self.app.delete_history(1)
            self.assertEqual(self.m.state()['cpm'],0)

    async def test_config(self):
        for k in ('counts_per_usvh','cps_per_usvh','mqtt_port','threshold'):
            with self.assertRaises(self.app.HTTPException):
                await self.app.put_config({k:0})
        await self.app.put_config({'mqtt_password':'sample','update_token':'ignored'})
        self.assertNotIn('update_token',self.m.cfg)
        self.assertFalse((await self.app.get_config())['mqtt_password'])
        await self.app.put_config({'mqtt_host':'localhost'})
        self.assertFalse(self.m.cfg['mqtt_password'])

    async def test_fallback(self):
        import io
        with patch('urllib.request.urlopen',side_effect=[TimeoutError(),io.BytesIO(b'[{"name":"v3.10.0"}]')]):
            self.assertTrue((await self.app.update_check())['available'])
