import os
import tempfile
import unittest
from unittest.mock import patch


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def test_busy_audio(self):
        from verify import check
        with patch.object(self.app.sd,'query_devices',side_effect=ValueError('busy')):
            check('pre',{'audio_device':0})

    def test_post_install(self):
        from verify import check
        import io,json
        def response(data):
            return io.BytesIO(json.dumps(data).encode())
        version=response({'info':{'version':self.app.APP_VERSION}})
        with patch('urllib.request.urlopen',side_effect=[version,response({'sample_rate':48000}),response([])]):
            check('post',{'audio_device':0})

    def test_failed_input(self):
        from verify import check
        import io,json
        def response(url,timeout):
            return io.BytesIO(json.dumps({'info':{'version':self.app.APP_VERSION},'sample_rate':0,'device_name':'error'}).encode())
        with patch('urllib.request.urlopen',side_effect=response),patch('time.sleep'),patch('builtins.print'),self.assertRaises(ValueError):
            check('post',{'audio_device':0})

    def test_audio_fallback(self):
        from unittest.mock import MagicMock
        broken, good = MagicMock(), MagicMock()
        broken.start.side_effect=ValueError('unsupported rate')
        self.m.cfg['audio_device']=0
        with patch.object(self.app.sd,'query_devices',return_value={'name':'USB','default_samplerate':48000}), patch.object(self.app.sd,'InputStream',side_effect=[broken,good]):
            self.m.restart_input()
            broken.close.assert_called_once()
            self.assertEqual(self.m.sample_rate,48000)
            self.m.stop_input()
            good.close.assert_called_once()

    def test_gpio(self):
        with patch.object(self.app,'GPIO_AVAILABLE',True), patch.object(self.app,'DigitalInputDevice',create=True):
            for profile in ('radiationd_gpio','dfrobot_gpio'):
                self.m.cfg['counter_type']=profile
                self.m.restart_input()
                self.assertEqual(self.m.gpio_input.when_deactivated,self.m._gpio_pulse)
                self.m.stop_input()

    def test_holdoff(self):
        for t in (100,100.02,100.09):
            self.m._register_pulse(t,self.m.cfg)
        self.assertEqual(self.m.total,2)

    def test_audit(self):
        from verify import audit
        audit({'dependencies':[{'vulns':[]}]},0)
        with self.assertRaises(RuntimeError):
            audit({'dependencies':[]},1)
        with self.assertRaises(RuntimeError):
            audit({'dependencies':[{'name':'test','vulns':[{'id':'test','fix_versions':['2']}]}]},1)

    def test_mqtt(self):
        with patch.object(self.app.mqtt,'Client') as client:
            self.m.cfg['mqtt_enabled']=True
            self.m.publish(self.m.state())
            client.return_value.publish.assert_any_call('minigeiger/cps','0',retain=True)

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
