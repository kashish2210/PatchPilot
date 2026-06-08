import React, { useState, useEffect } from 'react';
import { 
  LayoutDashboard, 
  Activity, 
  Settings, 
  ShieldCheck, 
  Clock, 
  CheckCircle2, 
  XCircle, 
  Search, 
  Bell,
  Terminal,
  Zap,
  ArrowUpRight,
  GitBranch,
  ChevronRight,
  RefreshCcw,
  Bug
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  LineChart, 
  Line, 
  XAxis, 
  YAxis, 
  CartesianGrid, 
  Tooltip, 
  ResponsiveContainer,
  AreaChart,
  Area
} from 'recharts';

const API_BASE = 'http://localhost:8000/api';

function App() {
  const [activeTab, setActiveTab] = useState('dashboard');
  const [stats, setStats] = useState({
    success_rate: 0,
    avg_mttr: 0,
    total_fixes: 0,
    time_saved: 0,
    activity_data: []
  });
  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [logs, setLogs] = useState([
    { id: 1, time: '02:05:01', type: 'INFO', msg: 'Initializing LogLoaderAgent for repository: patch-pilot-core' },
    { id: 2, time: '02:05:03', type: 'INFO', msg: 'Found 1 failed run (ID: 821941)' },
    { id: 3, time: '02:05:05', type: 'WARN', msg: 'Log ingestion triggered. Downloading 4.2MB ZIP archive...' },
  ]);

  const fetchData = async () => {
    try {
      // Fetch Stats
      const statsRes = await fetch(`${API_BASE}/stats`);
      const statsData = await statsRes.json();
      
      // Fetch Recent Runs
      const runsRes = await fetch(`${API_BASE}/runs?limit=5`);
      const runsData = await runsRes.json();

      setStats({
        success_rate: Math.round(statsData.success_rate || 0),
        avg_mttr: Math.round((statsData.avg_duration_seconds || 0) / 60),
        total_fixes: statsData.completed || 0,
        time_saved: Math.round((statsData.completed || 0) * 0.5 * 10) / 10, // 0.5h per fix
        activity_data: [
          { name: 'Mon', total_resolved: 0 },
          { name: 'Tue', total_resolved: 0 },
          { name: 'Wed', total_resolved: 0 },
          { name: 'Thu', total_resolved: 0 },
          { name: 'Fri', total_resolved: 0 },
          { name: 'Sat', total_resolved: 0 },
          { name: 'Sun', total_resolved: statsData.completed || 0 },
        ]
      });
      setRuns(runsData.runs || []);
      setLoading(false);
    } catch (error) {
      console.error('Failed to fetch data:', error);
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 5000); // Poll every 5s
    return () => clearInterval(interval);
  }, []);

  return (
    <div className="app-container">
      {/* Sidebar */}
      <aside className="sidebar">
        <div className="logo-container">
          <div className="logo-icon">
            <Zap size={20} fill="white" />
          </div>
          <span className="logo-text">PatchPilot</span>
        </div>

        <nav className="nav-links">
          <a 
            href="#" 
            className={`nav-item ${activeTab === 'dashboard' ? 'active' : ''}`}
            onClick={() => setActiveTab('dashboard')}
          >
            <LayoutDashboard size={20} />
            <span>Dashboard</span>
          </a>
          <a 
            href="#" 
            className={`nav-item ${activeTab === 'incidents' ? 'active' : ''}`}
            onClick={() => setActiveTab('incidents')}
          >
            <Activity size={20} />
            <span>Incidents</span>
          </a>
          <a 
            href="#" 
            className={`nav-item ${activeTab === 'settings' ? 'active' : ''}`}
            onClick={() => setActiveTab('settings')}
          >
            <Settings size={20} />
            <span>Settings</span>
          </a>
        </nav>

        <div className="sidebar-footer" style={{ marginTop: 'auto' }}>
          <div className="nav-item">
            <GitBranch size={20} />
            <span>Repository</span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="main-content">
        <header className="header">
          <div className="header-title">
            <h1>System Overview</h1>
            <p>Welcome back, Operator. Your pipelines are being monitored.</p>
          </div>
          <div className="header-actions" style={{ display: 'flex', gap: '1rem', alignItems: 'center' }}>
            <div className="search-bar" style={{ position: 'relative' }}>
              <Search size={18} style={{ position: 'absolute', left: '12px', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }} />
              <input 
                type="text" 
                placeholder="Search incidents..." 
                style={{ 
                  background: 'var(--bg-secondary)', 
                  border: '1px solid var(--border)', 
                  borderRadius: '10px', 
                  padding: '0.6rem 1rem 0.6rem 2.5rem',
                  color: 'white',
                  width: '260px'
                }} 
              />
            </div>
            <button className="btn btn-secondary" onClick={fetchData}><RefreshCcw size={18} /></button>
            <div className="user-profile" style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', paddingLeft: '1rem', borderLeft: '1px solid var(--border)' }}>
              <div style={{ width: '36px', height: '36px', borderRadius: '50%', background: 'linear-gradient(to bottom, #4f46e5, #7c3aed)', border: '2px solid var(--border)' }}></div>
              <span style={{ fontWeight: '600', fontSize: '0.9rem' }}>Shritu</span>
            </div>
          </div>
        </header>

        {/* Stats Grid */}
        <section className="stats-grid">
          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1 }} className="stat-card">
            <div className="stat-header">
              <div className="stat-icon" style={{ background: 'rgba(99, 102, 241, 0.1)', color: 'var(--accent-primary)' }}>
                <Activity size={20} />
              </div>
              <ArrowUpRight size={16} color="var(--success)" />
            </div>
            <div className="stat-value">{stats.success_rate}%</div>
            <div className="stat-label">Fix Success Rate</div>
            <div className="stat-trend trend-up">
              <span>+2.4% from last week</span>
            </div>
          </motion.div>

          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.2 }} className="stat-card">
            <div className="stat-header">
              <div className="stat-icon" style={{ background: 'rgba(16, 185, 129, 0.1)', color: 'var(--success)' }}>
                <Clock size={20} />
              </div>
              <ArrowUpRight size={16} color="var(--success)" />
            </div>
            <div className="stat-value">{stats.avg_mttr}m</div>
            <div className="stat-label">Avg. MTTR</div>
            <div className="stat-trend trend-up">
              <span>Optimized recovery</span>
            </div>
          </motion.div>

          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.3 }} className="stat-card">
            <div className="stat-header">
              <div className="stat-icon" style={{ background: 'rgba(245, 158, 11, 0.1)', color: 'var(--warning)' }}>
                <ShieldCheck size={20} />
              </div>
            </div>
            <div className="stat-value">{stats.total_fixes}</div>
            <div className="stat-label">Total Fixes</div>
            <div className="stat-trend">
              <span style={{ color: 'var(--text-muted)' }}>Self-healed issues</span>
            </div>
          </motion.div>

          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.4 }} className="stat-card">
            <div className="stat-header">
              <div className="stat-icon" style={{ background: 'rgba(239, 68, 68, 0.1)', color: 'var(--error)' }}>
                <Zap size={20} />
              </div>
            </div>
            <div className="stat-value">{stats.time_saved}h</div>
            <div className="stat-label">Dev Time Saved</div>
            <div className="stat-trend trend-up">
              <span>Autonomous resolution</span>
            </div>
          </motion.div>
        </section>

        {/* Charts & Feed */}
        <section className="content-grid">
          <div className="panel animate-fade">
            <div className="panel-header">
              <h3>System Activity</h3>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <button className="btn btn-secondary" style={{ fontSize: '0.75rem', padding: '0.4rem 0.8rem' }}>Week</button>
                <button className="btn btn-primary" style={{ fontSize: '0.75rem', padding: '0.4rem 0.8rem' }}>Month</button>
              </div>
            </div>
            <div style={{ width: '100%', height: '300px', marginTop: '1rem' }}>
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={stats.activity_data}>
                  <defs>
                    <linearGradient id="colorFixes" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="var(--accent-primary)" stopOpacity={0.3}/>
                      <stop offset="95%" stopColor="var(--accent-primary)" stopOpacity={0}/>
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
                  <XAxis dataKey="name" stroke="var(--text-muted)" fontSize={12} axisLine={false} tickLine={false} dy={10} />
                  <YAxis stroke="var(--text-muted)" fontSize={12} axisLine={false} tickLine={false} />
                  <Tooltip 
                    contentStyle={{ background: 'var(--bg-secondary)', border: '1px solid var(--border)', borderRadius: '12px' }}
                    itemStyle={{ color: 'white' }}
                  />
                  <Area type="monotone" dataKey="total_resolved" stroke="var(--accent-primary)" strokeWidth={3} fillOpacity={1} fill="url(#colorFixes)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="panel animate-fade" style={{ display: 'flex', flexDirection: 'column' }}>
            <div className="panel-header">
              <h3>Recent Incidents</h3>
              <RefreshCcw size={16} color="var(--text-muted)" cursor="pointer" onClick={fetchData} />
            </div>
            <div className="incident-list">
              {loading ? (
                <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '2rem' }}>Loading incidents...</div>
              ) : runs.length > 0 ? (
                runs.map((run, idx) => (
                  <motion.div 
                    key={run.run_id}
                    initial={{ opacity: 0, x: 20 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: 0.1 * idx }}
                    className="incident-item"
                  >
                    <div className="incident-info">
                      <div className={`status-badge status-${run.status}`}>
                        {run.status}
                      </div>
                      <div className="incident-details">
                        <h4>{run.repo_full_name}</h4>
                        <p>{run.root_cause || run.workflow_name}</p>
                      </div>
                    </div>
                    <ChevronRight size={18} color="var(--text-muted)" />
                  </motion.div>
                ))
              ) : (
                <div style={{ color: 'var(--text-muted)', textAlign: 'center', padding: '2rem' }}>No incidents recorded yet.</div>
              )}
            </div>
            <button className="btn btn-secondary" style={{ marginTop: 'auto', width: '100%', justifyContent: 'center' }}>
              View All History
            </button>
          </div>
        </section>

        {/* Detail Section */}
        <section style={{ marginTop: '2.5rem' }}>
          <div className="panel animate-fade">
             <div className="panel-header">
               <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
                 <Terminal size={20} color="var(--accent-primary)" />
                 <h3>Live Diagnostic Terminal</h3>
               </div>
               <span style={{ fontSize: '0.8rem', color: 'var(--success)', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                 <div style={{ width: '8px', height: '8px', borderRadius: '50%', background: 'var(--success)', boxShadow: '0 0 10px var(--success)' }}></div>
                 Agent Connected
               </span>
             </div>
             <div style={{ 
               background: '#000', 
               borderRadius: '12px', 
               padding: '1.5rem', 
               fontFamily: '"JetBrains Mono", monospace', 
               fontSize: '0.85rem',
               color: '#d1d5db',
               border: '1px solid rgba(255,255,255,0.05)',
               minHeight: '200px',
               maxHeight: '300px',
               overflowY: 'auto'
             }}>
               {logs.map(log => (
                 <div key={log.id} style={{ color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
                   [{log.time}] <span style={{ color: log.type === 'WARN' ? 'var(--warning)' : log.type === 'ERROR' ? 'var(--error)' : 'var(--accent-primary)' }}>{log.type}:</span> {log.msg}
                 </div>
               ))}
               <div style={{ display: 'flex', gap: '2px' }}>
                 <span style={{ color: 'var(--accent-primary)' }}>$</span>
                 <motion.div 
                    animate={{ opacity: [1, 0] }} 
                    transition={{ repeat: Infinity, duration: 0.8 }}
                    style={{ width: '8px', height: '1.2rem', background: 'var(--accent-primary)', marginLeft: '4px' }}
                 />
               </div>
             </div>
          </div>
        </section>
      </main>
    </div>
  );
}

export default App;
