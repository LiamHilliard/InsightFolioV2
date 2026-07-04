import React, { useEffect, useState } from 'react';
import { LogOut } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';
import StyledButton from '../form/StyledButton';
import { useAuth } from '../../contexts/AuthContext';
import './TopNav.css';

type Page = 'dashboard' | 'portfolio' | 'watchlist';

const TopNav: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { logout } = useAuth();
  const [activePage, setActivePage] = useState<Page>('dashboard');

  useEffect(() => {
    if (location.pathname.startsWith('/portfolio')) {
      setActivePage('portfolio');
    } else if (location.pathname.startsWith('/watchlist')) {
      setActivePage('watchlist');
    } else if (location.pathname.startsWith('/dashboard')) {
      setActivePage('dashboard');
    }
  }, [location.pathname]);

  const handleLogout = () => {
    logout();
    navigate('/');
  };

  return (
    <header className="top-nav">
      <div className="top-nav__inner">
        <div className="top-nav__group">
          <div className="top-nav__brand">
            Insight<span>Folio</span>
          </div>

          <nav className="top-nav__links" aria-label="Primary">
            <StyledButton
              active={activePage === 'dashboard'}
              onClick={() => navigate('/dashboard')}
            >
              Dashboard
            </StyledButton>
            <StyledButton
              active={activePage === 'portfolio'}
              onClick={() => navigate('/portfolio')}
            >
              Portfolio
            </StyledButton>
            <StyledButton
              active={activePage === 'watchlist'}
              onClick={() => navigate('/watchlist')}
            >
              Watchlist
            </StyledButton>
          </nav>
        </div>

        <button
          className="top-nav__logout"
          type="button"
          onClick={handleLogout}
        >
          <LogOut className="top-nav__logout-icon" aria-hidden="true" />
          <span>Logout</span>
        </button>
      </div>
    </header>
  );
};

export default TopNav;
